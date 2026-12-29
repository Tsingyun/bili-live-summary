#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Fun-ASR-Nano 原生时间戳转写离线回归（不加载 FunASR 模型、不耗 API 配额）。

2026-12-29 重写：对应 funasr 1.5.0 + 新版 Nano checkpoint 的原生 CTC
token 时间戳路径，SenseVoice 与旧 VAD 二次切段已全面废弃。

覆盖 14 项：
  [1]-[5] caption_rows 分句、完整性校验与异常时间戳拦截
  [6]-[8] asr_segments 正常产出、时间偏移、垃圾短句过滤
  [9]-[11] 降级 sentence_info 与空结果保护
  [12]-[13] CUDA 连续错误早停与非 CUDA 异常不误触发早停
  [14] 生成参数含 merge_byte_tokens / sentence_timestamp='vad'

跑法：python selftest_asr_batch.py（bili-archive venv）
"""
import os
import sys
from unittest import mock

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import transcribe as TR  # noqa: E402

PASS = 0
FAIL = []


def check(name, cond, detail=''):
    global PASS
    if cond:
        PASS += 1
        print('  [PASS] %s' % name)
    else:
        FAIL.append(name)
        print('  [FAIL] %s  %s' % (name, detail))


class Log:
    def __init__(self):
        self.lines = []

    def __call__(self, msg, level='INFO'):
        self.lines.append(str(msg))

    def error(self, msg):
        self.lines.append('ERROR ' + str(msg))

    def warning(self, msg):
        self.lines.append('WARN ' + str(msg))

    warn = warning


def toks(seq):
    """seq: [(token, start_s, end_s), ...]"""
    return [{'token': t, 'start_time': s, 'end_time': e} for t, s, e in seq]


class FakeModel:
    def __init__(self, result=None, exc=None):
        self.result = result if result is not None else [{}]
        self.exc = exc
        self.calls = []

    def generate(self, **kw):
        self.calls.append(kw)
        if self.exc:
            raise self.exc
        return self.result


def main():
    # [1] caption_rows 正常按句号分句
    rows = TR.caption_rows(toks([
        ('你', 1.00, 1.05), ('好', 1.06, 1.11), ('。', 1.11, 1.11),
        ('今', 1.30, 1.35), ('天', 1.36, 1.41), ('真', 1.42, 1.47), ('棒', 1.48, 1.53),
    ]))
    check('1 句号分句且无丢字',
          [r['text'] for r in rows] == ['你好。', '今天真棒'], rows)

    # [2] 时间戳重叠拦截
    try:
        TR.caption_rows(toks([('你', 1.0, 1.5), ('好', 1.2, 1.6)]))
        ok = False
    except ValueError:
        ok = True
    check('2 重叠时间戳被拦截', ok)

    # [3] 时间戳倒退拦截
    try:
        TR.caption_rows(toks([('你', 2.0, 2.1), ('好', 1.9, 2.2)]))
        ok = False
    except ValueError:
        ok = True
    check('3 倒退时间戳被拦截', ok)

    # [4] 无效 token 拦截
    try:
        TR.caption_rows([{'token': '', 'start_time': 0.0, 'end_time': 0.1}])
        ok = False
    except ValueError:
        ok = True
    check('4 空 token 被拦截', ok)

    # [5] 空白差异容忍（英文词间空格）
    rows = TR.caption_rows(toks([
        ('hello', 0.1, 0.3), (' ', 0.3, 0.3), ('world', 0.35, 0.55), ('。', 0.55, 0.55),
    ]))
    check('5 空白差异被容忍且不丢字', len(rows) == 1 and 'hello' in rows[0]['text'], rows)

    # [6] asr_segments 正常产出
    tseq = toks([('你', 1.0, 1.05), ('好', 1.06, 1.11), ('。', 1.11, 1.11),
                 ('今', 1.40, 1.45), ('天', 1.46, 1.51), ('棒', 1.52, 1.57)])
    m = FakeModel([{'text': '你好。今天棒', 'timestamps': tseq}])
    segs = TR.asr_segments(m, 'dummy.wav', {'transcribe': {}}, 0.0, Log())
    check('6 原生时间戳产出 2 句', len(segs) == 2, segs)
    check('6b 文本正确', [x[2] for x in segs] == ['你好。', '今天棒'], segs)

    # [7] offset_sec 偏移
    m = FakeModel([{'text': '你好。今天棒', 'timestamps': tseq}])
    segs = TR.asr_segments(m, 'dummy.wav', {'transcribe': {}}, 600.0, Log())
    check('7 偏移 600s 生效', abs(segs[0][0] - 601.0) < 0.01 and abs(segs[1][0] - 601.4) < 0.01, segs)

    # [8] 垃圾短句过滤
    m = FakeModel([{'text': '嗯。你好呀', 'timestamps': toks([
        ('嗯', 0.1, 0.2), ('。', 0.2, 0.2), ('你', 0.5, 0.55), ('好', 0.56, 0.61), ('呀', 0.62, 0.67)])}])
    segs = TR.asr_segments(m, 'dummy.wav', {'transcribe': {}}, 0.0, Log())
    check('8 纯语气词被过滤', [x[2] for x in segs] == ['你好呀'], segs)

    # [9] token 流与 text 不一致 → 降级 sentence_info
    m = FakeModel([{'text': '完全不同', 'timestamps': tseq,
                    'sentence_info': [{'start': 1000, 'end': 1600, 'text': '你好'}]}])
    segs = TR.asr_segments(m, 'dummy.wav', {'transcribe': {}}, 0.0, Log())
    check('9 一致性校验失败降级 sentence_info', len(segs) == 1 and segs[0][2] == '你好', segs)

    # [10] 无 timestamps 有 sentence_info
    m = FakeModel([{'text': '你好', 'sentence_info': [
        {'start': 500, 'end': 1200, 'text': '你好'},
        {'start': 2000, 'end': 2600, 'text': '嗯'}]}])
    segs = TR.asr_segments(m, 'dummy.wav', {'transcribe': {}}, 10.0, Log())
    check('10 sentence_info 兜底且过滤垃圾', len(segs) == 1 and abs(segs[0][0] - 10.5) < 0.01, segs)

    # [11] 两者都无 → []
    m = FakeModel([{'text': ''}])
    segs = TR.asr_segments(m, 'dummy.wav', {'transcribe': {}}, 0.0, Log())
    check('11 无时间戳无句子返回空', segs == [], segs)

    # [12] CUDA 连续 3 次错误早停
    TR._CUDA_FAIL['n'] = 0
    m = FakeModel(exc=RuntimeError('CUDA error: unknown error'))
    fatal = False
    for _ in range(3):
        try:
            TR.asr_segments(m, 'dummy.wav', {'transcribe': {}}, 0.0, Log())
        except RuntimeError as e:
            if '早停' in str(e):
                fatal = True
    check('12 CUDA 连续 3 次早停', fatal and TR._CUDA_FAIL['n'] == 3, TR._CUDA_FAIL)
    TR._CUDA_FAIL['n'] = 0

    # [13] 非 CUDA 异常不累计早停计数
    m = FakeModel(exc=ValueError('decode boom'))
    segs = TR.asr_segments(m, 'dummy.wav', {'transcribe': {}}, 0.0, Log())
    check('13 非 CUDA 异常不触发早停', segs == [] and TR._CUDA_FAIL['n'] == 0, TR._CUDA_FAIL)

    # [14] 生成参数确认原生时间戳路径
    m = FakeModel([{'text': '你好', 'timestamps': toks([('你', 0.1, 0.2), ('好', 0.3, 0.4)])}])
    TR.asr_segments(m, 'dummy.wav', {'transcribe': {'batch_size_s': 300}}, 0.0, Log())
    kw = m.calls[0]
    check('14 原生时间戳参数齐全',
          kw.get('merge_vad') is False and kw.get('sentence_timestamp') == 'vad'
          and kw.get('merge_byte_tokens') is True and kw.get('language') == '中文'
          and kw.get('batch_size_s') == 120.0, kw)

    print('\n结果：%d 项通过，%d 项失败 %s' % (PASS, len(FAIL), FAIL if FAIL else ''))
    sys.exit(1 if FAIL else 0)


if __name__ == '__main__':
    main()
