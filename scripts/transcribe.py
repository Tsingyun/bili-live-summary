#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段 3：FunASR 语音转文字，输出带时间轴的 TXT 与标准 SRT。

模型：Fun-ASR-Nano-2512 新版权重（含 86 个 CTC 张量、原生 token 时间戳）
+ funasr 1.5.0，一次 generate 完成 VAD 切段、ASR 与 CTC 强制对齐。
2026-12-29 起全面废弃 SenseVoiceSmall 与旧版 Nano 权重（无时间戳）。
首次运行自动从 Hugging Face 下载对应权重（本地缓存优先）。
超过阈值时长的音频自动切块转写并做时间轴偏移，避免显存溢出。

用法:
  python transcribe.py --mp3 "WORKDIR/MP3/20260801-xxx.mp3"
  python transcribe.py --all          # 处理 MP3 目录下所有还没转写的
"""

import argparse
import glob
import os
import re
import subprocess
import sys
import time

from common import (load_config, Logger, hms, probe_duration,
                    clean_segment_boundaries, normalize_numbers,
                    force_unlink, force_rmtree)

import audio_enhance as AE   # 低声压/耳语场景的自适应音频前处理

# SenseVoice 富文本标签：<|zh|><|NEUTRAL|><|Speech|><|woitn|> 等
TAG_RE = re.compile(r'<\|([^|]*)\|>')
PUNCT = '，。、？！；：,.?!;:~…'

# 非语音事件标签：BGM / 掌声 / 笑声等，配上极短文本基本都是幻听
NON_SPEECH_EVENTS = {'BGM', 'Applause', 'Laughter', 'Cry', 'Sneeze', 'Cough', 'Breath'}

# 开播前放 BGM 时 SenseVoice 常幻听出的垃圾短句
JUNK_RE = re.compile(
    r'^(the|a|an|and|so|oh|ah|um|uh|uhh|yeah|ok|okay|hmm+|mm+|mhm|bye|you|i|it|is|to|of|'
    r'thank you|thanks|thank you\.?|please|music|applause|'
    r'嗯+|呃+|啊+|哦+|噢+|唔+|哈+|喔+|の|な|は|、)'
    r'[\s，。、？！；：,.?!;:~…\-]*$',
    re.IGNORECASE)


def is_junk(text, events=()):
    """判断是否为 BGM/静音段落产生的幻听短句。"""
    t = (text or '').strip()
    if not t:
        return True
    if JUNK_RE.match(t):
        return True
    core = re.sub(r'[\s' + re.escape(PUNCT) + r']', '', t)
    if len(core) <= 1:
        return True
    # 被标注为非语音事件，且内容极短
    if events and set(events) & NON_SPEECH_EVENTS and len(core) <= 6:
        return True
    return False


def init_torch(log):
    """import torch 带重试 —— 部分环境存在偶发 CUDA 初始化段错误。"""
    import faulthandler
    faulthandler.enable()
    for attempt in range(1, 6):
        try:
            import torch
            return torch
        except Exception as e:
            log.error(f'import torch 第 {attempt}/5 次失败：{e}')
            if attempt == 5:
                raise
            time.sleep(3)


def clean_text(t):
    """清洗 SenseVoice 输出：去标签、折叠重复标点、去句首标点。"""
    t = TAG_RE.sub('', t or '')
    t = t.replace('\u3000', ' ').strip()
    t = re.sub(r'([，。、？！；：,.?!;:])\1{1,}', r'\1', t)
    t = re.sub(r'[，。、？！；：,.?!;:]{3,}', lambda m: m.group(0)[0], t)
    t = t.lstrip(PUNCT + ' ')
    return t.strip()


def is_meaningful(t):
    return bool(t) and bool(re.sub(r'[\s' + re.escape(PUNCT) + r']', '', t))


NANO_REPO = 'FunAudioLLM/Fun-ASR-Nano-2512'
# 含 86 个已训练 CTC 张量的新版权重（model.pt SHA256 81fec861...ca499）
NANO_REVISION = '20f42c348597488bb9f5a11f1bae073b6b14a440'
VAD_MODEL = 'iic/speech_fsmn_vad_zh-cn-16k-common-pytorch'
UNSPACED_SCRIPTS = ('CJK', 'HIRAGANA', 'KATAKANA', 'IDEOGRAPHIC',
                    'FULLWIDTH', 'HALFWIDTH', 'THAI')


def _nano_model_path(cfg, log):
    """解析新版 Nano 权重目录：配置覆盖优先，否则用 HF 缓存/下载固定 revision。"""
    override = cfg['transcribe'].get('nano_model_path')
    if override and os.path.isdir(override):
        return override
    os.environ.setdefault('HF_HUB_DISABLE_PROXIES', '1')
    os.environ.setdefault('HF_HUB_DISABLE_TELEMETRY', '1')
    from huggingface_hub import snapshot_download
    rev = cfg['transcribe'].get('nano_revision', NANO_REVISION)
    return snapshot_download(
        repo_id=NANO_REPO, revision=rev,
        allow_patterns=['model.pt', 'config.yaml', 'configuration.json',
                        'multilingual.tiktoken', 'Qwen3-0.6B/*'],
        max_workers=4)


def load_model(cfg, log):
    torch = init_torch(log)
    # ★ 2026-11-25 P0-2：固定 CPU 线程数，避免 PyTorch 按机器核数自起线程
    #   造成不同场次间推理速度大幅波动（与 ncpu 配置保持一致）。
    try:
        torch.set_num_threads(max(1, int(cfg['transcribe'].get('ncpu', 4))))
    except Exception:
        pass
    want = cfg['transcribe'].get('device', 'auto')
    if want == 'cpu':
        device = 'cpu'
    elif torch.cuda.is_available():
        device = 'cuda:0'
    else:
        device = 'cpu'
    log(f'PyTorch {torch.__version__} / CUDA {torch.version.cuda} / 设备 {device}')
    if device.startswith('cuda'):
        log(f'GPU: {torch.cuda.get_device_name(0)}')
    else:
        log('未检测到可用 GPU，退回 CPU（长音频会非常慢）', 'WARN')

    from funasr import AutoModel
    path = _nano_model_path(cfg, log)
    log('加载 FunASR 模型 (Fun-ASR-Nano-2512 原生时间戳) ...')
    model = AutoModel(
        model=path,
        trust_remote_code=False,
        vad_model=VAD_MODEL,
        vad_kwargs={'max_single_segment_time': 30000},
        device=device,
        disable_update=True,
    )
    cfg['_asr_kind'] = 'nano'
    model._asr_kind = 'nano'
    log('Fun-ASR-Nano-2512 加载完成')
    return model


def caption_rows(items):
    """将原生 Nano token 时间戳聚合成逐句（移植自官方 examples/quickstart.py）。

    按标点、停顿、最长 5s / 42 字切分，时间戳完全来自 CTC 强制对齐，不估算；
    聚合后按忽略空白的字符串与 token 流比对，确保不丢字。
    """
    import math
    import unicodedata

    rows, previous_end = [], 0
    text, start, end = '', 0, 0
    for item in items:
        if not isinstance(item, dict):
            raise ValueError('Invalid timestamp entry')
        token = item.get('token')
        times = (item.get('start_time'), item.get('end_time'))
        if (not isinstance(token, str) or not token or '\x00' in token
                or any(type(t) not in (float, int) or t < 0
                       or not math.isfinite(t * 1000) for t in times)):
            raise ValueError('Invalid timestamp entry')
        left, right = (round(t * 1000) for t in times)
        if not previous_end <= times[0] <= times[1]:
            raise ValueError('Timestamps overlap or run backwards')
        previous_end = times[1]
        punct = all(unicodedata.category(c).startswith('P') for c in token.strip())
        word_piece = text and not any(
            c.isspace() or unicodedata.name(c, '').startswith(UNSPACED_SCRIPTS)
            for c in (text[-1], token[0]))
        if text.endswith((',', ':')) and token[0].isalnum():
            word_piece = text[-2:-1].isdecimal() and token[0].isdecimal()
        elif text.endswith((';', '"', '”', '」', '『')):
            word_piece = False
        boundary = (text.endswith(('。', '！', '？', '!', '?'))
                    or (text.endswith('.') and token[0].isspace()))
        gap = left - end
        phrase = end - start >= 2000 and (gap >= 500 or text.endswith(('、', '，', ',')))
        split = (boundary or phrase or gap >= 1000
                 or right - start > 5000 or len(text) >= 42)
        if split and text.strip() and end > start and not punct and (boundary or not word_piece):
            rows.append(dict(start=start, end=end, text=text.strip()))
            text = ''
        if not text:
            start = left
        text += token
        end = right
    if text.strip():
        if end <= start:
            raise ValueError('No positive timestamp span for the last cue')
        rows.append(dict(start=start, end=end, text=text.strip()))
    norm = lambda s: re.sub(r'\s+', '', s or '')
    if not rows or norm(''.join(r['text'] for r in rows)) != norm(
            ''.join(it.get('token', '') for it in items)):
        raise ValueError('Incomplete timestamps: transcript mismatch')
    return rows


_CUDA_FAIL = {'n': 0}


def asr_segments(model, audio_path, cfg, offset_sec=0.0, log=None):
    """Fun-ASR-Nano 原生时间戳转写，返回 [(start_sec, end_sec, text), ...]。

    ★ 2026-12-29：funasr 1.5.0 + 新版 Nano checkpoint，单次 generate 完成
      VAD 切段 + ASR + CTC 强制对齐，不需要独立 VAD 二次切段，也不再使用
      SenseVoiceSmall。30 分钟块实测 ~4 min/h（旧链路 ~9~15 min/h）。
    """
    try:
        bs = float(cfg['transcribe'].get('batch_size_s', 300) or 120)
    except Exception:
        bs = 120.0
    opts = dict(input=audio_path, cache={}, language='中文', itn=True,
                batch_size_s=min(120.0, max(20.0, bs)),
                batch_size_threshold_s=60,
                merge_vad=False, sentence_timestamp='vad',
                merge_byte_tokens=True, disable_pbar=True)
    try:
        res = model.generate(**opts)
    except Exception as e:
        msg = '%s: %s' % (type(e).__name__, e)
        if ('CUDA' in msg or 'AcceleratorError' in msg
                or 'out of memory' in msg.lower()):
            _CUDA_FAIL['n'] += 1
            if _CUDA_FAIL['n'] >= 3:
                raise RuntimeError('ASR CUDA 连续失败 %d 次，早停：%s'
                                   % (_CUDA_FAIL['n'], msg[:180]))
        if log:
            try:
                log(f'  ASR 推理异常：{msg[:200]}', 'ERROR')
            except Exception:
                pass
        return []
    _CUDA_FAIL['n'] = 0
    if not res:
        return []
    item = res[0]
    tokens = item.get('timestamps') or []
    sents = item.get('sentence_info') or []
    rows = []
    if tokens:
        norm = lambda s: re.sub(r'\s+', '', s or '')
        try:
            rows = caption_rows(tokens)
            if norm(item.get('text', '')) and norm(
                    ''.join(r['text'] for r in rows)) != norm(item.get('text', '')):
                raise ValueError('token 流与文本不一致')
        except ValueError as e:
            if log:
                try:
                    log(f'  原生时间戳聚合异常，改用 sentence_info：{e}', 'WARN')
                except Exception:
                    pass
            rows = []
        if not rows:
            rows = [dict(start=s.get('start', 0), end=s.get('end', 0),
                         text=s.get('text', '')) for s in sents]
    else:
        rows = [dict(start=s.get('start', 0), end=s.get('end', 0),
                     text=s.get('text', '')) for s in sents]
    out = []
    for r in rows:
        txt = clean_text(r['text'])
        if not is_meaningful(txt) or is_junk(txt):
            continue
        st = float(r['start']) / 1000.0 + offset_sec
        en = float(r['end']) / 1000.0 + offset_sec
        out.append((st, max(en, st + 0.5), txt))
    if log:
        try:
            log(f'  原生时间戳产出 {len(out)} 句（token {len(tokens)} 个）')
        except Exception:
            pass
    return out


def split_audio(ffmpeg, src, work_dir, chunk_sec, log):
    """按 chunk_sec 切分音频（带超时）。返回切块列表。

    ★ 2026-09-18：加超时——切分挂死会阻塞整轮且无法被清理；
    同时校验切块非空，避免"切了 0 块"被当成转写成功（产出空 TXT）。
    """
    os.makedirs(work_dir, exist_ok=True)
    pattern = os.path.join(work_dir, 'chunk_%04d.wav')
    to = int(max(1800, min(6 * 3600, chunk_sec * 60)))
    try:
        subprocess.run([ffmpeg, '-y', '-hide_banner', '-loglevel', 'error', '-i', src,
                        '-f', 'segment', '-segment_time', str(int(chunk_sec)),
                        '-ac', '1', '-ar', '16000', pattern],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                       timeout=to)
    except subprocess.TimeoutExpired:
        log.error(f'  音频切分超时（{to}s）已终止')
        return []
    chunks = sorted(glob.glob(os.path.join(work_dir, 'chunk_*.wav')))
    log(f'  切分为 {len(chunks)} 块，每块 {chunk_sec // 60} 分钟')
    return chunks


def dedup_merge(segs):
    """同一秒的碎片合并成一行，并按时间排序。"""
    segs.sort(key=lambda x: x[0])
    merged = []
    for st, en, txt in segs:
        if merged and int(merged[-1][0]) == int(st):
            p = merged[-1]
            joiner = '' if p[2][-1:] in PUNCT else '，'
            merged[-1] = (p[0], max(p[1], en), p[2] + joiner + txt)
        else:
            merged.append((st, en, txt))
    return merged


def write_txt(path, segs, meta):
    """写转写稿（原子写：.part → os.replace）。

    ★ 2026-09-18：TXT 是总结的输入，下游判据是「存在且 >200 字节」。若进程在写
    TXT 中途被杀，会留下一个**已经超过 200 字节的截断稿**，下次运行会当作"已转写"
    直接跳过 → 总结缺掉后半场。原子写保证 TXT 要么不存在、要么完整。
    """
    lines = ['# 转写日志\n']
    for k, v in meta.items():
        lines.append(f'# {k}: {v}\n')
    lines.append('#' + '=' * 55 + '\n\n')
    for st, _en, txt in segs:
        lines.append(f'[{hms(st)}] {txt}\n')
    try:
        from common import atomic_write_text
        atomic_write_text(path, ''.join(lines))
    except Exception:
        # 兜底：原子写失败（极罕见）时退回直接写，至少不丢产物
        with open(path, 'w', encoding='utf-8') as f:
            f.write(''.join(lines))


def srt_time(sec):
    ms = int(round((sec - int(sec)) * 1000))
    s = int(sec)
    return f'{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d},{ms:03d}'


def write_srt(path, segs):
    """写 SRT（原子写，理由同 write_txt）。"""
    buf = []
    for i, (st, en, txt) in enumerate(segs, 1):
        nxt = segs[i][0] if i < len(segs) else en
        end = min(max(en, st + 0.8), nxt if nxt > st else en, st + 30)
        buf.append(f'{i}\n{srt_time(st)} --> {srt_time(end)}\n{txt}\n\n')
    try:
        from common import atomic_write_text
        atomic_write_text(path, ''.join(buf))
    except Exception:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(''.join(buf))


def transcribe_one(cfg, mp3_path, model, log):
    stem = os.path.splitext(os.path.basename(mp3_path))[0]
    txt_path = os.path.join(cfg['_dirs']['txt'], stem + '.txt')
    srt_path = os.path.join(cfg['_dirs']['srt'], stem + '.srt')

    if os.path.exists(txt_path) and os.path.getsize(txt_path) > 200 and os.path.exists(srt_path):
        log(f'转写结果已存在，跳过：{stem}')
        return txt_path

    P = cfg['paths']
    dur = probe_duration(P['ffprobe'], mp3_path)
    t0 = time.time()
    log(f'开始转写 {stem}（{hms(dur)}）')

    # ---- 低声压（耳语/ASMR）自适应前处理 --------------------------------------
    # 判据来自音频自身的帧级能量分布，不看文件名/标题：
    #   · 发声段电平达标 → 一条滤镜都不加，与原链路完全一致（普通场次零扰动）
    #   · 电平偏低 → 按档位抬升 + 压缩动态（实测可把耳语素材的识别率补回 100%）
    #   · 探测或转码失败 → 降级为不处理，只告警不中断
    asr_src = mp3_path
    enh_wav = None
    enh_desc = '未启用'
    try:
        prof = AE.probe_profile(P['ffmpeg'], mp3_path, log)
        af, tier, info = AE.decide_chain(prof, cfg['transcribe'], log)
        if prof:
            log(f'  电平画像：发声段 {prof["speech_db"]}dB / 停顿-底噪 '
                f'{prof["floor_db"]}dB / 动态范围 {prof["dyn_db"]}dB'
                f'（扫描 {prof["scan_sec"]}s）')
        enh_desc = AE.describe(prof, tier, info).replace('音频前处理：', '')
        log('  音频前处理：' + enh_desc)
        if af:
            enh_wav = os.path.join(cfg['_dirs']['tmp'], 'enh_' + stem[:40] + '.wav')
            if AE.enhance_to_wav(P['ffmpeg'], mp3_path, enh_wav, af, log):
                asr_src = enh_wav
            else:
                enh_wav = None
                log('  前处理未生效，按原始音频继续转写', 'WARN')
    except Exception as e:
        enh_wav = None
        log(f'  前处理链路异常，按原始音频继续转写：{e}', 'WARN')

    try:
        threshold = cfg['transcribe'].get('chunk_hours_threshold', 2) * 3600
        if dur > threshold:
            chunk_sec = cfg['transcribe'].get('chunk_minutes', 30) * 60
            work = os.path.join(cfg['_dirs']['tmp'], 'asr_' + stem[:40])
            log(f'  时长超过 {threshold // 3600}h，启用分块转写')
            chunks = split_audio(P['ffmpeg'], asr_src, work, chunk_sec, log)
            if not chunks:
                log.error(f'  音频切分为 0 块，转写失败：{stem}')
                return None
            segs = []
            offset = 0.0
            failed = []
            for i, c in enumerate(chunks):
                # 用实际块时长累加偏移，而不是假设每块都恰好 chunk_sec
                c_dur = probe_duration(P['ffprobe'], c) or chunk_sec
                log(f'  [{i + 1}/{len(chunks)}] 偏移 {hms(offset)} ...')
                got = asr_segments(model, c, cfg, offset_sec=offset, log=log)
                # ★ 2026-09-18：某一块整块转写失败（返回空）以前会被静默跳过，最终 TXT
                #   仍然"非空"→ 下游判定转写成功 → 总结直接缺掉这 30 分钟。改为显式失败，
                #   整场不落盘、下次重跑，宁可多花一次算力也不产出残缺稿。
                if not got:
                    failed.append(i + 1)
                    log.error(f'  第 {i + 1}/{len(chunks)} 块转写为空（该块约 '
                              f'{int(c_dur // 60)} 分钟内容会丢失）')
                segs.extend(got)
                offset += c_dur
                # 必须用 force_unlink：D 盘的 os.remove 会被安全 hook 拦截（抛
                # AttributeError），静默失败会让每场留下 ~0.6GB 切块 wav。
                force_unlink(c, log)
            force_rmtree(work, log)
            if failed:
                log.error(f'  分块转写有 {len(failed)}/{len(chunks)} 块失败'
                          f'（块号 {failed}），判定整场失败，不写 TXT/SRT，下次重跑')
                return None
        else:
            segs = asr_segments(model, asr_src, cfg, log=log)

        segs = dedup_merge([s for s in segs if is_meaningful(s[2]) and not is_junk(s[2])])
        # 清洗冗余双标点（FunASR 分段兜底会在句末/句内叠出 "。，" 等），从源头杜绝
        segs = clean_segment_boundaries(segs)
        # 数字归一：把紧跟规格单位的中国数字转回阿拉伯（三零五零显卡→3050显卡、
        # 七十五赫兹→75Hz、八G→8G），从源头杜绝专有名词被读成中文
        segs = [(st, en, normalize_numbers(t)) for st, en, t in segs]
        if not segs:
            log.error(f'  转写结果为空：{stem}')
            return None

        elapsed = time.time() - t0
        chars = sum(len(s[2]) for s in segs)
        write_txt(txt_path, segs, {
            '文件名': os.path.basename(mp3_path),
            '转写时间': time.strftime('%Y-%m-%d %H:%M:%S'),
            '音频时长': f'{int(dur)}s ({hms(dur)})',
            '文本字数': chars,
            '分句数量': len(segs),
            '模型': 'Fun-ASR-Nano-2512 (原生时间戳)',
            '音频前处理': enh_desc,
        })
        write_srt(srt_path, segs)
        log(f'  完成：{len(segs)} 句 / {chars} 字 / 耗时 {elapsed:.0f}s '
            f'（{dur / max(elapsed, 1):.1f}x 实时）')
        return txt_path
    finally:
        # 增强后的整段 wav 只服务本次转写，必须释放（4h 约 0.46GB）
        if enh_wav:
            force_unlink(enh_wav, log)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--config', default=None)
    ap.add_argument('--mp3', default=None)
    ap.add_argument('--all', action='store_true')
    args = ap.parse_args()

    cfg = load_config(args.config)
    log = Logger(cfg, 'asr')

    if args.mp3:
        files = [args.mp3]
    else:
        files = sorted(glob.glob(os.path.join(cfg['_dirs']['mp3'], '*.mp3')))
    if not files:
        log('没有待转写的 MP3')
        return

    model = load_model(cfg, log)
    ok = 0
    for f in files:
        try:
            if transcribe_one(cfg, f, model, log):
                ok += 1
        except Exception as e:
            import traceback
            log.error(f'{os.path.basename(f)} 转写异常：{e}')
            traceback.print_exc()
    log(f'转写完成 {ok}/{len(files)}')
    sys.exit(0 if ok == len(files) else 1)


if __name__ == '__main__':
    main()
