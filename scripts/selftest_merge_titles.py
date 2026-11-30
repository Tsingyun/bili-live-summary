# -*- coding: utf-8 -*-
"""自测：同一场多段标题不同时的箭头串联规则（2026-12-01）。"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import daily_pipeline as DP

ok = 0
def check(name, cond):
    global ok
    if cond:
        ok += 1
        print('PASS', name)
    else:
        print('FAIL', name)
        sys.exit(1)

# 1) 两段不同标题 → 箭头串联
check('two titles', DP.merge_session_titles(['陪你这个猪过周一！唱唱聊聊', '陪你这个猪过周一！玩奥日2！'])
      == '陪你这个猪过周一！唱唱聊聊→玩奥日2！')
# 2) 三段、后两段同标题 → 去重后串联（本次 11-30 实况）
check('dedup consecutive', DP.merge_session_titles(
    ['陪你这个猪过周一！唱唱聊聊', '陪你这个猪过周一！玩奥日2！', '陪你这个猪过周一！玩奥日2！'])
      == '陪你这个猪过周一！唱唱聊聊→玩奥日2！')
# 3) 单段 → 原样
check('single', DP.merge_session_titles(['陪你这个猪过周一！唱唱聊聊']) == '陪你这个猪过周一！唱唱聊聊')
# 4) 全部相同 → 单个
check('all same', DP.merge_session_titles(['A', 'A', 'A']) == 'A')
# 5) 空列表 → 空串
check('empty', DP.merge_session_titles([]) == '')
# 6) 保留顺序
check('order', DP.merge_session_titles(['B', 'A', 'B']) == 'B→A')
# 7) 首尾空白清理
check('strip', DP.merge_session_titles(['  A  ', ' B ']) == 'A→B')

print('ALL %d PASS' % ok)
