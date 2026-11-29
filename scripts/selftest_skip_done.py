# -*- coding: utf-8 -*-
"""run_scheduled 已完成日期跳过闸门的离线自测（只读真实 state）。"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('run_scheduled', os.path.join(HERE, 'run_scheduled.py'))
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)

checks = []
def ck(name, cond):
    checks.append((name, bool(cond)))

# 真实配置只读验证
cfg_path = r'D:/岁己直播自动总结/config.json'
if os.path.isfile(cfg_path):
    cfg = rs._load_cfg(os.path.dirname(cfg_path))
    ck('真实 state：11-28 已完成', rs._target_date_is_done(cfg, '2026-11-28') is True)
    ck('真实 state：11-29 未完成', rs._target_date_is_done(cfg, '2026-11-29') is False)
else:
    ck('真实配置存在', False)

# 异常降级：读不到 state 时不能误跳过
import types
fake = types.ModuleType('common')
def boom(_cfg):
    raise RuntimeError('state unreadable')
fake.load_state = boom
old = sys.modules.get('common')
sys.modules['common'] = fake
try:
    ck('读不到 state 时返回 False', rs._target_date_is_done({}, '2026-11-28') is False)
finally:
    if old is None:
        sys.modules.pop('common', None)
    else:
        sys.modules['common'] = old

fake2 = types.ModuleType('common')
fake2.load_state = lambda _cfg: {'done_dates': ['2026-11-28', '2026-11-29']}
sys.modules['common'] = fake2
try:
    ck('命中 done_dates', rs._target_date_is_done({}, '2026-11-29') is True)
    ck('未命中 done_dates', rs._target_date_is_done({}, '2026-11-30') is False)
finally:
    if old is None:
        sys.modules.pop('common', None)
    else:
        sys.modules['common'] = old

ck('目标日期解析：显式 --date', rs._resolve_target_date(['--date', '2026-11-28']) == '2026-11-28')
ck('目标日期解析：参数带 --', rs._resolve_target_date(['--', '--date', '2026-11-27']) == '2026-11-27')

fails = [n for n, c in checks if not c]
print('结果：%d 项通过，%d 项失败' % (len(checks) - len(fails), len(fails)))
for n in fails:
    print('  [FAIL]', n)
sys.exit(1 if fails else 0)
