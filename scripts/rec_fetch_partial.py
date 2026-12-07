# -*- coding: utf-8 -*-
"""从录播站按日期把某一场的**分段逐段下载**，不合并，直接落位到录播根目录。

用途：直播仍在进行时，先把已经录好的分段抓回本地（录制器格式命名），
      等直播结束后再做合并/总结，避免一直等整场录完。

与 rec_fetch_date.py 的区别：
  · **不做 concat 合并**（不产出 mp4），只做「下载 → 逐段 ffprobe 校验 → 改名落位」
  · **不跑管线**
  · 末段仍在写入时，服务端长度会变，下载不收敛则退化为「收下已抓到的分片」

命名：20261207-202503-121-标题.flv → 录制-<uid>-20261207-202503-121-标题.flv
      （daily_pipeline 默认正则要求含 uid，且 MP4 视为交付件、FLV 才是源）

用法：
  python rec_fetch_partial.py --date 2026-12-07 --config <cfg> [--dry-run]
                              [--session 0] [--gap 1800]
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding='utf-8')
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from common import load_config, Logger, hms  # noqa: E402
import darkpy_rec as D  # noqa: E402

NAME_RE = re.compile(r"^(?P<date>\d{8})-(?P<time>\d{6})-(?P<num>\d+)-(?P<title>.+)\.flv$")


def bytes_of(v):
    """'3.64GB' / '639.2MB' / 数字 → 字节（与 rec_fetch_date 的解析口径一致）。"""
    if v is None:
        return 0
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip().upper().replace(' ', '')
    m = re.match(r'^([\d.]+)(TB|GB|MB|KB|B)?$', s)
    if not m:
        return 0
    n = float(m.group(1))
    mul = {'TB': 1024 ** 4, 'GB': 1024 ** 3, 'MB': 1024 ** 2,
           'KB': 1024, 'B': 1}[m.group(2) or 'B']
    return int(n * mul)


def dur_of(ffprobe, path, timeout=180):
    try:
        cp = subprocess.run([ffprobe, '-v', 'error', '-show_entries', 'format=duration',
                             '-of', 'default=nw=1:nk=1', path],
                            capture_output=True, text=True, timeout=timeout)
        return float((cp.stdout or '0').strip() or 0)
    except Exception:
        return 0.0


def room_uid(cfg):
    """从 darkpy.room_dir 或 local.root 解析房间号（'25788785-xxx' → 25788785）。"""
    for src in ((cfg.get('darkpy') or {}).get('room_dir'),
                (cfg.get('local') or {}).get('root')):
        s = os.path.basename((src or '').rstrip('\\/'))
        m = re.match(r'^(\d+)', s)
        if m:
            return m.group(1)
    return ''


def rec_to_local_name(uid, rec_name):
    m = NAME_RE.match(rec_name)
    if not m:
        return None
    return '录制-%s-%s-%s-%s-%s.flv' % (uid, m.group('date'), m.group('time'),
                                       m.group('num'), m.group('title'))


def fetch_partial(cfg, log, ymd, gap=1800, session_idx=0, dry_run=False):
    """逐段下载并落位，返回 0 成功 / 非 0 失败码。"""
    ffprobe = cfg['paths']['ffprobe']
    root = (cfg.get('local') or {}).get('root') or ''
    if not root or not os.path.isdir(root):
        log('local.root 不可用：%s' % root, 'ERROR')
        return 6
    work = (cfg.get('darkpy') or {}).get('work_dir') or os.path.join(
        cfg.get('_dirs', {}).get('base', '.'), '_darkpy')
    os.makedirs(work, exist_ok=True)

    uid = room_uid(cfg)
    if not uid:
        log('无法解析房间号（darkpy.room_dir / local.root 需以数字开头）', 'ERROR')
        return 2
    log('房间号：%s    日期：%s    目标目录：%s' % (uid, ymd, root))

    files = D.fetch_index(cfg, log)
    if not files:
        log('录播站列目录为空', 'ERROR')
        return 2
    sessions = D.sessions_for_date(files, ymd, gap, log)
    log('该日开播的场次：%d 场' % len(sessions))
    for i, s in enumerate(sessions):
        total = sum(bytes_of(f.get('size')) for f in s)
        log('  [%d] %d 段 / %.2f GB：%s → %s'
            % (i, len(s), total / 1024.0 ** 3, s[0]['name'], s[-1]['name']))
    if not sessions:
        log('该日无场次', 'ERROR')
        return 1
    if session_idx >= len(sessions):
        log('--session %d 越界（只有 %d 场）' % (session_idx, len(sessions)), 'ERROR')
        return 2
    session = sessions[session_idx]

    log('目标场次 [%d]：%d 段，逐段下载、不合并' % (session_idx, len(session)))
    for f in session:
        tgt = rec_to_local_name(uid, f['name'])
        exist = os.path.exists(os.path.join(root, tgt)) if tgt else False
        log('    %-52s %6.2f GB  %s%s'
            % (f['name'], bytes_of(f.get('size')) / 1024.0 ** 3,
               f['start'].strftime('%m-%d %H:%M:%S') if f.get('start') else '?',
               '  （本地已存在）' if exist else ''))
    if dry_run:
        log('--dry-run：不下载，到此为止')
        return 0

    npar = max(1, min(int((cfg.get('darkpy') or {}).get('parallel_downloads', 3)),
                      len(session)))

    def _one(f):
        dest = os.path.join(work, f['name'])
        t0 = time.time()
        # ★ 落位目录里已有这一段但比站点小 → 说明上次抓的是「直播中的快照」。
        #   把它当成断点续传的基座（逐字节前缀），只补差的那些字节，
        #   避免把几 GB 整段重下。copy 不改动根目录文件，续传失败也不影响它。
        tgt_have = os.path.join(root, rec_to_local_name(uid, f['name']) or '')
        exp = bytes_of(f.get('size'))
        part = dest + '.part'
        if (tgt_have and os.path.exists(tgt_have) and exp
                and os.path.getsize(tgt_have) >= exp * 0.99):
            log('  本地已完整（%.2f GB），跳过下载：%s'
                % (os.path.getsize(tgt_have) / 1024.0 ** 3, f['name']))
            return f, tgt_have, 0.0, False
        if (tgt_have and os.path.exists(tgt_have) and not os.path.exists(dest)
                and not os.path.exists(part)):
            have = os.path.getsize(tgt_have)
            if exp and have < exp * 0.99:
                log('  本地已有该段 %.2f/%.2f GB，作为续传基座，只补差额'
                    % (have / 1024.0 ** 3, exp / 1024.0 ** 3))
                try:
                    shutil.copyfile(tgt_have, part)
                except Exception as e:
                    log('  续传基座准备失败（改整段重下）：%s' % e, 'WARN')
        exp_b = int((f.get('size_gb') or 0) * 1024 ** 3) or exp
        got = D.download_one(cfg, log, f['name'], dest, expect_bytes=exp_b)
        if got:
            return f, got, time.time() - t0, False
        part = dest + '.part'
        if os.path.exists(part) and os.path.getsize(part) > 200 * 1024 ** 2:
            log('  末段下载未收敛，改用已抓到的分片：%s（%.2f GB）'
                % (f['name'], os.path.getsize(part) / 1024.0 ** 3), 'WARN')
            return f, part, time.time() - t0, True
        return f, None, time.time() - t0, False

    log('分段下载并发度：%d' % npar)
    results = {}
    t_all = time.time()
    if npar <= 1:
        for f in session:
            results[f['name']] = _one(f)
    else:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        with ThreadPoolExecutor(max_workers=npar) as pool:
            futs = [pool.submit(_one, f) for f in session]
            for fu in as_completed(futs):
                try:
                    r = fu.result()
                except Exception as e:
                    log('下载线程异常：%s' % e, 'ERROR')
                    continue
                results[r[0]['name']] = r
    log('下载阶段结束：%.0fs' % (time.time() - t_all))

    landed, failed = [], []
    for f in session:
        r = results.get(f['name'])
        if not r or not r[1]:
            log('下载失败：%s' % f['name'], 'ERROR')
            failed.append(f['name'])
            continue
        _, src, _sec, partial = r
        d = dur_of(ffprobe, src)
        size = os.path.getsize(src)
        log('  校验 %-48s %.2f GB / %s %s'
            % (f['name'][:48], size / 1024.0 ** 3, hms(d),
               '（不完整，直播录制中）' if partial else ''))
        if d <= 0:
            log('  分段不可读，保留在 %s 待排查' % src, 'ERROR')
            failed.append(f['name'])
            continue

        tgt = os.path.join(root, rec_to_local_name(uid, f['name']))
        if os.path.exists(tgt) and os.path.getsize(tgt) >= size:
            log('  目标已存在且不小于本次下载，跳过落位：%s' % os.path.basename(tgt))
            landed.append((os.path.basename(tgt), os.path.getsize(tgt), d, partial))
            continue
        if os.path.exists(tgt):
            os.replace(tgt, tgt + '.old')   # 旧的偏小，先挪开避免直接覆盖丢数据
        os.replace(src, tgt)
        if os.path.exists(tgt + '.old'):
            try:
                os.remove(tgt + '.old')     # 新版已落位且校验过 → 清掉暂存的旧快照
            except Exception:
                pass
        log('  已落位：%s（%.2f GB / %s）'
            % (os.path.basename(tgt), size / 1024.0 ** 3, hms(d)))
        landed.append((os.path.basename(tgt), size, d, partial))

    log('==== 汇总 ====')
    for n, sz, d, partial in landed:
        log('  ✓ %-52s %6.2f GB  %s%s'
            % (n[:52], sz / 1024.0 ** 3, hms(d), '  [未完结]' if partial else ''))
    for n in failed:
        log('  ✗ %s' % n, 'ERROR')
    log('落位 %d 段 / 失败 %d 段（未合并，源分段保留在录播根目录）'
        % (len(landed), len(failed)))
    return 0 if not failed else 7


def main():
    ap = argparse.ArgumentParser(description='录播站分段下载（不合并，落位到录播根目录）')
    ap.add_argument('--date', required=True, help='直播日期 YYYY-MM-DD（场次首段所在日）')
    ap.add_argument('--config', help='配置文件路径')
    ap.add_argument('--gap', type=int, default=1800, help='同场相邻段最大间隙秒数')
    ap.add_argument('--session', type=int, default=0, help='该日第几场（从 0 起）')
    ap.add_argument('--dry-run', action='store_true', help='只列清单不下载')
    args = ap.parse_args()

    cfg_path = args.config or os.path.join(_HERE, 'config.json')
    cfg = load_config(cfg_path)
    cfg['_config_path'] = cfg_path
    log = Logger(cfg, tag='rec-partial')
    return fetch_partial(cfg, log, args.date, gap=args.gap,
                         session_idx=args.session, dry_run=args.dry_run)


if __name__ == '__main__':
    sys.exit(main())
