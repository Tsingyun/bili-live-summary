#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""概要（内容概要）校验与概要位豁免离线回归。

起因：2026-12-30 多场概要模型把整场时间轴复读成 1000~24822 字，
写入 Word 后又被健康检查当正文加粗，用户看到「近期总结没有摘要了」。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import regen_gemini_v2 as RG
import docx_healthcheck as HC
from docx import Document

PASS = 0
FAIL = 0


def check(name, cond):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print('  FAIL:', name)


def main():
    print('== selftest_overview ==')
    good = '岁己在这场直播中先与饼干岁聊了设备调试，随后进入多人合作游戏，' + '一路配合解谜、互相吐槽，气氛轻松热闹。' * 8
    check('正常单段 prose 通过', RG.is_valid_overview(good))
    check('带时间戳拒绝', not RG.is_valid_overview('[00:04:59] ' + good))
    check('多行拒绝', not RG.is_valid_overview(good + '\n[01:03:00] ' + good))
    check('超长复读拒绝', not RG.is_valid_overview(good * 40))
    check('过短拒绝', not RG.is_valid_overview('岁己开播了。'))
    check('空文本拒绝', not RG.is_valid_overview('   '))
    check('markdown 开头拒绝', not RG.is_valid_overview('**概要**' + good))
    check('列表拒绝', not RG.is_valid_overview('- ' + good))

    lines = ['[00:%02d:00] 岁己聊了第%d个话题。' % (i % 60, i) for i in range(120)]
    sampled = RG.sample_overview_lines(lines, 70)
    check('采样上限 70', len(sampled) == 70)
    check('采样保头', sampled[0] == lines[0])
    check('采样保尾', sampled[-1] == lines[-1])
    check('不足上限原样返回', RG.sample_overview_lines(lines[:20], 70) == lines[:20])

    sys_p = RG.build_overview_sys({'summarize': {'streamer': '岁己', 'audience': '饼干岁'}})
    check('系统提示词含主播名', '岁己' in sys_p and '饼干岁' in sys_p)
    check('系统提示词禁时间戳', '严禁出现 [HH:MM:SS]' in sys_p)

    # 概要位豁免：H2 后第一段带时间戳也不被强制加粗；正文段仍被加粗
    doc = Document()
    doc.add_heading('岁己直播总结_2026年12月 2026年12月20日20点场', level=2)
    p_ov = doc.add_paragraph()
    r_ov = p_ov.add_run('[00:04:59] ' + good)
    p_meta = doc.add_paragraph('直播日期 2026-12-20  |  时长 03:10:05  |  7/7 段')
    p_body = doc.add_paragraph()
    r_body = p_body.add_run('[00:04:59] 岁己开场向饼干岁道歉。')
    fd, tmp = tempfile.mkstemp(suffix='.docx')
    os.close(fd)
    try:
        doc.save(tmp)
        rep = HC.check_doc(tmp, fix=True)
        d2 = Document(tmp)
        q = [p for p in d2.paragraphs if p.text.strip()]
        ov_r = next(p for p in q if p.text.startswith('[00:04:59] 岁己在这场直播')).runs[0]
        body_r = next(p for p in q if p.text == '[00:04:59] 岁己开场向饼干岁道歉。').runs[0]
        check('概要位不被强制加粗', not ov_r.bold)
        check('正文段仍加粗', bool(body_r.bold))
        check('健康检查无异常', isinstance(rep, dict))
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)

    print('结果：%d/%d 通过' % (PASS, PASS + FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
