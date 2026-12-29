# bili-live-summary · AI 上手手册（通用版）

> 给 AI / 接手者阅读。读完本文件即可独立运行、排障、扩展这套「直播录播 → 总结 → 月度 Word + 逐句原文 DOCX + 无损 MP4」全链路，无需再翻聊天记录。
> ★ 2026-12-09 最新交付契约：**不导出 MP3、不压缩、不上传、Qwen-only、自动入口 = Windows 计划任务**。下文 MP3 / 压缩 / Gemini 段落均为历史留档，以「0. 一句话目标」与「1.5 最新工作流速查」为准。
> 本 skill **完全配置驱动、零主播专有数据**：每个主播用一个独立工作目录 + 一份 config.json 即可运行，不动任何代码。

---

## 0. 一句话目标

把**某位 B站主播**的每日直播录播，自动变成 **3 个成品文件**（具体主播由工作目录的 config 决定）：

1. **AI 总结的 Word 文档**（放在 `output.doc_dir` 指定目录，按月归档；岁己 = `C:\Users\Tsing\DeskBox\文档`）
2. **逐句原文汇总 DOCX**（每场一份，时间戳 + 正文逐句成段，放在 `transcript_docx.out_dir`；岁己 = `C:\Users\Tsing\DeskBox\文档\总结`）
3. **无损 MP4**（FLV `-c copy` 无损转封装 / 多段 concat 合并，**不带 `_merged` 后缀**，落**本地录播根目录**、永久保留；MP4 = 任务完成信号，校验通过后清零删源 FLV）

**不再生成**：归档 MP3（`mp3_export.enabled=false`）、压缩版 `_compressed.mp4`（`compress.enabled=false`）、上传（`upload.auto_enabled=false`）。历史 MP3 / 压缩段均为留档。

来源优先级：**本地录播目录优先；本地没有才去 B站合集兜底**。

> 下文用 **岁己（SUI，B站 UID 1954091502）** 作为「已落地的具体主播」示例值，方便对照；换成别的女主播 / UP主时，只需把这些示例值替换为新主播的配置，**代码一行不改**。

---

## 0.5 新 AI 接手 / 开场白模板（给接手的 AI 用）

当你（新 AI）要接手这套管线时，开场白应能让原系统被正确定位、并让对方快速给你正确权限。直接复制下面这段作为开场（把 `<...>` 替换为实际值）：

```
你好，我接手「bili-live-summary」这套 B站直播录播自动总结管线。
请帮我确认以下信息，我就能独立运行 / 排障：

1. 工作目录在哪？（默认 `D:\直播自动总结`，岁己在 `D:\岁己直播自动总结`）
   里面应有 config.json / state.json / hotwords.md / prompt_original.txt。
2. 每日自动化是哪个？（automation_update 的 id，岁己是 automation-1786280495470，每天 04:00）
3. 跑管线的 python 环境是哪个？（默认用 bili-archive venv 里的 python.exe）
4. 录播原始文件放哪个本地根目录？（config.local.root，岁己是 D:\录播\25788785-岁己SUI）
5. B站合集 series_id / mid 是多少？（config.series，岁己 mid=1954091502 / series_id=2609053）
6. 模型 Key 在哪？（`config.summarize.modelscope_api_key` 或环境变量 `MODELSCOPE_API_KEY`；当前 Qwen-only，魔搭单模型 200 次/日、RPM30）
7. 总结用的 Word 落哪个目录、命名什么？（config.output.doc_dir / doc_name_pattern）
8. 有没有还需保留的特殊规则（如某日期不要合并、热词保护名单）？

确认后我先 `daily_pipeline.py --workdir "<工作目录>" --dry-run` 验证选片，再正式跑。
```

> 关键原则：**所有差异都在工作目录的 config / hotwords / prompt 里，skill 代码零改动**。不要为某个主播去改 skill 内的脚本。

---

## 1.5 最新工作流速查（2026-12-09 定版）

| 主题 | 当前规则（代码已核实） |
|---|---|
| 交付三件套 | 月度 Word + 逐句原文 DOCX + 无损 MP4（不带 `_merged`、落录播根目录） |
| MP3 / 压缩 / 上传 | 三者全部停用：`mp3_export.enabled=false` / `compress.enabled=false` / `upload.auto_enabled=false` |
| MP4 = 完成信号 | 单段 `remux_single.py -c copy`、多段 concat；时长≥源 95% + 首尾解码后落位；校验通过清零删源 FLV |
| 模型 | 魔搭专用：`MODELS_MS_ONLY` 魔搭 4 模型链，链首 `deepseek-ai/DeepSeek-V4-Pro-0813`（2026-12-19 实测综合最优）；Gemini 弃用 |
| ASR | `Fun-ASR-Nano-2512` 新版（funasr 1.5.0，原生 token 时间戳），`caption_rows` 聚合成逐句；2026-12-29 起废弃 SenseVoice 与旧 VAD 二次切段 |
| 自动入口 | Windows 计划任务 `BiliLiveSummary_Daily`（04:20+06:20）+ `BiliLiveSummary_Pending`（手动补跑）；WorkBuddy 自动化 PAUSED |
| 会话内补跑 | 写 `logs/pending_run.json`（`argv` 必须含 `["--","--date",日期,"--force"]`）+ `Start-ScheduledTask BiliLiveSummary_Pending`；**长流程绝不 `run_in_background`**（Job Object 回收） |
| 取源 | 每次实时 `ls` 录播根 + `source_decider.py`；缺 >5 分钟 / 低画质 / 无源才下 rec 完整版；rec 不可达但本地有源→LOCAL |
| 直播未结束 | `rec_fetch_partial.py --date` 逐段抓已录好的、不合并；结束后补齐 → 查 FLV 头 `onMetaData.duration` 与末尾 pts，失真就 `-c copy -f flv` 修头 → 全 FLV 统一 concat → MP4 |
| 已完成日期 | `state.done_dates` 闸门，已总结日期跳过取源/补档/管线（`--force` 才强制），防删源后重下第二份 |
| 同日多场 / 同场拆分 | 同日多场定向补跑加 `--skip-source`（放 `--` 前）；同场上下半场用 `BLS_ONLY_FILE`（可逗号多文件）/`BLS_KEEP_SOURCE=1`/`BLS_SKIP_GUARD=1`，先总结上半场、录完补下半场再整合 |
| 提示词 | `WORKDIR/prompt_original.txt` 为权威（写死岁己/饼干岁），改它才生效；字数契约单段 200–350 字、信息点 6–8 |
| 运行汇报 | 每次末尾附模型名/次数/token 表格，写 `logs/usage/usage_<时间戳>.md`；生成汇报不得中断运行中任务 |

---

## 1. 每日怎么跑（唯一入口）

每天由 **Windows 计划任务 `BiliLiveSummary_Daily`** 触发（04:20 主跑 / 06:20 失败兜底，经 `scripts/silent/run_BiliLiveSummary_Daily.vbs` 静默拉起 `run_scheduled.py`）。**2026-11-15 起 04:00 的 WorkBuddy 自动化 `automation-1786280495470` 已永久停用（PAUSED）**，避免双入口同一天重复运行；`run_scheduled.py` 另有「今天已成功则跳过」的日级幂等守卫。手动补跑用下面这两条命令：

```bat
"C:\Users\Tsing\.workbuddy\binaries\python\envs\bili-archive\Scripts\python.exe" -u "C:\Users\Tsing\.workbuddy\skills\bili-live-summary\scripts\daily_pipeline.py" --workdir "D:\岁己直播自动总结"
```

- `daily_pipeline.py` 是 **唯一管线入口**，内置完整流程，不要再拆成 `local_priority.py` / `run_pipeline.py`（那两个已被取代，仅供参考）。
- ★ `completeness_guard.py` **已接入主管线**（步骤 1.5）；它曾长期只挂在废弃的 `local_priority.py` 上，导致 11-13 残缺本地版被直接总结。勿再把它摘下来。
- 脚本自带 **单实例锁**（`.daily_pipeline.lock`）和 **断点续跑**（state 占位 + TXT/SRT 存在性判定）。
- 退出码：`0`=全部成功、`1`=个别失败（下次自动重试）、`3`=网络未就绪。
- `--workdir` 可省略（靠 `_workdir.json` 指针 / `BILI_WORKDIR` 推断），但显式写更清晰、免歧义。

手动 / 排障命令：

```bat
:: 只预览会处理哪些、跳过哪些，不碰任何文件（强烈建议先跑这个）
python daily_pipeline.py --workdir "D:\岁己直播自动总结" --dry-run

:: 只处理某一天（定向重跑 / 补跑），如 8/24 漏了
python daily_pipeline.py --workdir "D:\岁己直播自动总结" --date 2026-08-24
```

> 运行环境必须用上面的 `bili-archive` venv（已装 torch / FunASR / python-docx / requests）。
> 工作目录指针在 `scripts/_workdir.json`（岁己 = `D:\岁己直播自动总结`），config 即该目录下的 `config.json`。

---

## 2. 5 步流程（脚本自动完成，无需人工干预）

| 步 | 动作 | 关键函数 / 脚本 | 产出 |
|---|---|---|---|
| 1 | **监测本地根目录**（`config.local.root`）的新录播（flv/mp4，直接放根目录） | `scan_root_sessions` | 待处理 session 列表；录制中/已处理的自动跳过 |
| 2 | **有本地新文件 → 本地总结**：抽 16k 音频 → FunASR(Nano) 转写 → 热词纠正 → **逐句原文 DOCX（步骤 2.5）** → Qwen 切块总结 → 写 Word；写 `LOCAL-*` 占位 | `process_video_source` + `regen_gemini_v2.process_session` + `transcript_docx` | Word 章节 + 原文 DOCX + state 占位 |
| 3 | **缺失检查 + 三级补档**：对照「实际直播日历」（rec站 ∪ 本地 ∪ B站标题）找缺失日期，按 本地 → rec.darkpy.cn → B站 顺序补 | `backfill.stage` + `darkpy_rec.fetch_and_prepare` + `bilibili_fallback(only_dates=…)` | 补齐的场次也写 Word/state 占位；输出逐日结论 |
| 4 | ~~导出识别专用 MP3~~（**2026-11-29 起已停用，`mp3_export.enabled=false`**）：不再生成任何 MP3 | `mp3_export.export_for_local`（不再调用） | 无 |
| 5 | **FLV → 无损 MP4 交付件**：单段 `remux_single.py -c copy` 转封装、多段 concat 合并，**不带 `_merged`**，落录播根目录；校验通过后清零删源 FLV | `remux_single.remux` / `prepare_session` | `<basename>.mp4`（= 完成信号） |
| 5b | **B站录播归档**（不压缩）→ 把下载 MP4 原样挪到日期子目录 | `_archive_bilibili_mp4` | `录播根目录/YYYY-MM-DD/<原名>.mp4` |

> 第 2 步处理完本地新文件后，步骤 3 **默认跳过**（2026-11-14 起补档需显式 `--backfill` 开启）：只有显式开启时才对照实际直播日历补缺失日期，已覆盖的日期不会重复处理。
> **备份优先级（2026-09-05）**：本地 → rec.darkpy.cn（第二备份，更新及时，优先于 B站）→ B站（第三备份）。
> ★ **用户规则（2026-11-29 最终，优先级最高）**：**不导出 MP3、不压缩、不上传**。`mp3_export.enabled=false`、`compress.enabled=false`、`upload.auto_enabled=false`。每场只交付 Word + 逐句原文 DOCX + 无损 MP4。下方 2026-08/09/11 的 MP3 / 压缩 / 上传描述均为历史留档，仅作代码兼容说明。
> ★ **配套代码（2026-11-15）**：`cleanup_originals.run_sweep` 在 `compress.enabled=false` 时首行直接返回；主管线开跑前/收尾两次清扫都不会删任何原始 MP4，杜绝历史遗留 `_compressed.mp4` 触发误删。
> ★ **用户规则（2026-11-15）：自动上传彻底停用**。`upload.auto_enabled=false`（工作目录 config 与示例配置）；Windows 计划任务 `BiliUpload_Daily` 已 `Disabled`、WorkBuddy 06:00 自动化已 `PAUSED`；`auto_upload_daily.py` 主入口在开关关闭时零扫描零写入直接退出。压缩取消后本就无 `*_compressed.mp4` 可传，cookie 亦失效，下方上传描述均为历史。
> **用户规则（2026-08-29）**：B站兜底录播跑完流程后**留下 MP4、不压缩**（`bilibili.keep_mp4=true`、`compress=false`）。
> **用户规则（2026-09-05）**：rec站补档的场次与本地录播同等压缩归档，不保留原始大文件。
> **用户规则（2026-09-08，最新）**：压缩后的 MP4 **不用 MP4/ 文件夹**，统一 `out_dir_mode=date_subfolder` 直接输出到「录播根目录/YYYY-MM-DD/」日期文件夹（mp4_folder / mp4_date_folder 模式搁置）。
> **用户规则（2026-09-08，最新）**：归档 MP3 输出到 `C:\Users\Tsing\DeskBox\文档`（与 Word 总结同目录，`mp3_export.out_dir`），不再放录播根目录。
> ★ **用户规则（2026-11-15，音质最新且优先级最高）**：归档 MP3 **只用于送千问做音频识别**，「音质可以全面降低，满足普通的转录需求就可以」→ `mp3_export.bitrate=64k / ar=16000 / channels=1`；下方 2026-08/09 的「中质量 / 192k」描述均为历史。

---

## 2.5 两道防复发护栏（2026-11-15 新增，勿回退）

**① 本地完整性护栏（`local_completeness_guard` / 步骤 1.5）**
- 触发时机：步骤 1 扫出待处理本地场次之后、步骤 2 转写之前。
- 判据：拿 `sessions_for_date()` 的 rec 站场次，按**本地会话时间窗**匹配（一晚两场时不会拿总时长当分母），`本地时长 / rec 站同场时长 < cover_ratio(0.8)` → 疑似截断。
- 动作：残片**移到** `工作目录/quarantine/<日期>/`（保留不删，铁律）→ 调 `rec_fetch_date.fetch_date(no_pipeline=True)` 拉完整版落位并还原 mtime → 重新扫描纳入**本轮**步骤 2。
- 补档失败：自动回滚残片到原位、阻断该场（不写 `done_dates`、不出残稿）、本轮退出码 1 → 06:20 兜底重跑。
- rec 站不可达 / ffprobe 失效时**跳过校验、不阻塞**；ffprobe 取不到时长时退化为体积比对。
- 关掉：`config.local_completeness_guard.enabled=false`（不建议）。

**② 日级幂等守卫（`logs/daily_run_guard.json`）**
- `daily_pipeline` 仅在 `BLS_TRIGGER=scheduled` 且**正常完成**、且不是 `--dry-run` / `--date` 定向重跑时写当天成功标记。
- `run_scheduled.py` 启动前读它：今天已成功 → 直接跳过（04:20 跑完，06:20 不再空跑）。失败 / 中断 / 护栏阻断都不写 → 06:20 兜底语义保留。
- 强制重跑：`run_scheduled.py -- --force`（`--force` 只在调度层消费，不透传给管线）。
- 04:00 自动化与 04:20 计划任务曾构成双入口（11-14 04:01 自动化跑完整流程、04:20 又跑一轮）；现已停用 04:00，计划任务是**唯一自动入口**。

---

## 3. 目录与文件约定（务必遵守）

### 本地录播根目录（示例 `D:\录播\25788785-岁己SUI`）
- 录制器产出的原始文件 **直接放根目录**（不在日期子目录里）：
  `录制-25788785-20260824-203245-785-陪你这个猪过周一！5070ti版.flv`
  命名规则：`录制-<UID>-<YYYYMMDD>-<HHMMSS>-<idx>-<标题>.<ext>`
  （自定义命名需在 config.local.name_regex 里提供含 `date`/`time`/`title` 命名组的正则）
- **flv 通常是录制中的临时格式，且可能在录制过程中被监测到**——脚本用「大小稳定 + 修改时间够老」判定文件已写完，否则整段跳过，避免截半。
- 处理完成后根目录会留下：每场一个**无损 MP4 交付件**（不带 `_merged`、不压缩、永久保留）+ 历史遗留的 `YYYY-MM-DD\` 子目录（旧压缩片）。源 FLV 在 MP4 校验通过后清零删除；**不再生成任何 MP3**。

### 视频产物位置（**2026-11-15 起：压缩停用，保留原始 MP4**；以下为历史规则，仅供代码兼容参考）
- **本地录播 & rec站补档**：压缩后输出到 **`录播根目录/YYYY-MM-DD/`** 日期文件夹（源已在同日期目录则直接复用、不重复建层），文件 `<原名>_compressed.mp4`（用户规则 2026-09-08：**不要 MP4/ 文件夹，直接用日期命名文件夹**）。
- 曾被试用又搁置的模式（代码仍兼容、配置勿再用）：`mp4_folder`（2026-09-05，统一 `根/MP4/`）、`mp4_date_folder`（2026-09-06，`根/MP4/YYYY-MM-DD/`）。
- 日期从文件名里的 8 位日期 `20260824` 解析（自动跳过 UID 等非法日期串）。
- `replace_original=true` 时压缩成功且 ffprobe 校验通过后**一律直接永久删除原视频**（`replace_mode` 已统一为 `delete`，省空间、不进回收站/不备份/无需确认；旧版 `recycle` 分支已废弃——本机回收站会堆积导致磁盘爆满）。**压缩失败不动原文件**。
- **B站源**：**不压缩**，原样保留下载到的 MP4，按直播日期归档到 `根目录/YYYY-MM-DD/`（默认 `bilibili.keep_mp4=true`）。设 `keep_mp4=false` 才删除下载视频。

### 工作目录 `D:\岁己直播自动总结`（运行时产物，config 所在）
```
config.json            # 唯一配置（不进 git）
state.json             # 处理进度 / 去重占位
TXT/  SRT/  MP3/       # 转写文本 / 字幕 / 16k 临时音频
logs/  tmp/  merged/    # 日志 / 临时 / 合并中间视频
_darkpy/               # rec.darkpy.cn 下载的 FLV + 合并中间 MP4（补档成功即清，失败保留续跑）
hotwords.md            # 热词替换表（转写后纠正用）
prompt_original.txt    # 总结用的 system prompt
```

### 交付物最终落点（示例，岁己）
| 交付物 | 位置 |
|---|---|
| Word 总结 | `C:\Users\Tsing\DeskBox\文档\岁己直播总结_{year}年{month}月.docx`（同月同一文档，分页追加） |
| 逐句原文 DOCX（每场一份） | `transcript_docx.out_dir\<basename>.docx`（岁己 = `C:\Users\Tsing\DeskBox\文档\总结`） |
| 视频（本地录播） | `本地根目录\<原名>.mp4`（**无损转封装/合并、不带 `_merged`、不压缩、永久保留**） |
| 视频（rec站补档） | `本地根目录\YYYY-MM-DD\<原名>.mp4`（原样归档，不压缩） |
| 视频（B站兜底） | `本地根目录\YYYY-MM-DD\<原名>.mp4`（**不压缩，原样保留**） |

### ~~归档 MP3 音质规格~~（**2026-11-29 起已停用，历史留档**）

~~归档 MP3 **只用于送千问做音频识别**，不用于收听。用户要求「音质可以全面降低，满足普通的转录需求就可以」，
因此 `mp3_export` 默认导出 **16 kHz / 单声道 / 64 kbps**（`config.mp3_export.bitrate / ar / channels`）：

- 阿里云百炼 `qwen3-asr-flash` / `qwen3-asr-flash-filetrans` 输入端统一重采样到 16 kHz，
  44.1 kHz 多出的 8–22 kHz 全被丢掉；录播 L/R 是单声道复制，`-ac 1` 零信息损失；
- 人声可懂度集中在 8 kHz 以下（基频 85–255 Hz、共振峰 300–3400 Hz、摩擦音 4–8 kHz），
  16 kHz 按 Nyquist 刚好完整覆盖；**别降到 8 kHz**（丢 4–8 kHz，词错率明显上升）；
- 64 kbps 足够干净语音；耳语 / ASMR / 多人重叠等保守场景把 `bitrate` 调到 `96k`；
- 实测（11-14 新衣回 6h11m）：旧规格 510.0 MB → 新规格约 170 MB（−67%），
  **基本不会再触发 500 MB 切 Part**，但切分规则保留兜底；
- 唱歌 / 音乐听感会明显发闷，需要收听版请另行单独导出，别改这个识别专用产物；
- 幂等规格门禁：补跑时若已有 MP3 的采样率/声道数不符合当前配置，`mp3_export` 会按新规格
  重导（旧文件在新 `.part` 校验通过前不删，靠 `os.replace` 覆盖），历史高码率归档也能自动降级。~~

> 以上 MP3 规格 / 切 Part 两节均为历史留档：**2026-11-29 起不再导出 MP3**，`mp3_export.enabled=false`；历史 MP3 用户手动删的属故意删，不补。

> 千问入参限制仍需遵守：`qwen3-asr-flash` 单次 ≤10 MB 且 ≤5 分钟（Base64 会膨胀 1/3），
> 长音频须切 ≤5 分钟片或走 `qwen3-asr-flash-filetrans`（≤2 GB / ≤12 小时，只收公网 URL）。

### ~~大 MP3 自动切成上下 Part~~（**已停用，历史留档**）

~~归档 MP3 生成后若超过 **500 MB**（`mp3_export.split_over_mb`，1 MB = 1048576 B），
`mp3_export.py` 自动调用 `scripts/mp3_split.py` 切成 `<原名>_Part1.mp3`（上）/
`<原名>_Part2.mp3`（下）：

- **无损**：`-c copy` 按时间切，不重编码；切点先在中点 ±90s 内找静音，找不到就精确等分；
- 段数 `n = max(2, ceil(大小 / 阈值))`，保证每段都不超阈值（6 小时场次天然是 2 段）；
- **完整原件默认保留**（`split_delete_original=false`），parts 与原件并存互不冲突；
- 原子写 `<part>.part`（显式 `-f mp3`）+ 总时长校验 + 幂等，切分失败不影响总结主流程；
- 历史大文件补切：`python scripts/mp3_split.py --config "<工作目录>\config.json" --scan`
  （或 `--file <mp3>`），先加 `--dry-run` 可只看切点不落盘。

---

## 4. 配置速查（`config.json` 关键项）

| 段 | 字段 | 含义 / 示例值（岁己） |
|---|---|---|
| `series` | `mid` / `series_id` | `1954091502` / `2609053`（B站合集，兜底用） |
| `latest_mode` | `mode` | `latest_by_live_date`；`since_live_date=2026-08-09` 硬下限 |
| `summarize` | `provider/model/use_gemini` | `modelscope` / `deepseek-ai/DeepSeek-V4-Pro-0813` / `false`（魔搭专用，Gemini 弃用） |
| `summarize` | `streamer` / `audience` | `岁己` / `饼干岁`（总结人称，prompt 占位符用） |
| `summarize` | `chunk_minutes` | `30`（**必须**按 30 分钟切块逐块发 AI） |
| `summarize` | `prompt_path` | 可选；指向含 `{streamer}`/`{audience}` 占位符的 prompt 文件 |
| `output` | `doc_dir` / `doc_name_pattern` | `C:\Users\Tsing\DeskBox\文档` / `岁己直播总结_{year}年{month}月.docx` |
| `transcribe` | `model` / `nano_revision` / `batch_size_s` | `nano`（新版 Fun-ASR-Nano-2512 原生时间戳）/ `20f42c34…` / `120`（上限） |
| `transcribe` | `chunk_hours_threshold` | `2`（>2h 音频先切块再转写，规避 FunASR VAD 截断；Nano 生产用 999=不切块，靠 VAD 分段） |
| `hotwords` | `enabled` / `path` | `true` / `hotwords.md`（相对工作目录）。**固定流程「转写→热词→总结」的第 2 步，勿跳过**：权威表在 `WORKDIR/hotwords.md`，改完立刻生效；改完跑 `python scripts/hotwords.py --audit` 查空转/冲突/危险级联 |
| `mp3_export` | `enabled` | **`false`（2026-11-29 起不再导出 MP3）**；bitrate/ar/channels/out_dir 等为历史留档 |
| `local_merge` | `enabled/max_gap_sec/allow_overlap_sec/exclude_dates` | 多段**先合并再总结**（禁止逐段总结）；场次判定**只看相邻间隙、不看日期变更**，跨 0 点连续段归属开播那一场；`allow_overlap_sec`(默认60) 容忍重连时的轻微负间隙；`exclude_dates` 显式强制不合并 |
| `compress` | `enabled` | **`false`（2026-11-15 用户规则：取消压缩流程）**；`out_dir_mode/replace_original` 等字段保留兼容但不再生效 |
| `compress` | `replace_mode` | 已统一为 `delete` = 压缩成功后直接永久删原视频（省空间，不进回收站/不备份/无需确认）；旧版 `recycle` 已废弃 |
| `compress` | `codec/target_size_gb/cq` | `hevc_nvenc` / `5` / `24` |
| `bilibili` | `keep_mp4` / `compress` | `true` / `false`（B站兜底录播**保留 MP4、不压缩**，归档到 `根目录/YYYY-MM-DD/`） |
| `darkpy` | `enabled/host/port/file_port/room_dir` | rec.darkpy.cn 第二备份：`true` / `rec.darkpy.cn` / `5144`(页面) / `5143`(文件) / `25788785-岁己SUI` |
| `darkpy` | `max_gap_sec/min_session_sec/work_dir` | 段归组间隙 `1800` / 不完整阈值 `600`s / `D:\岁己直播自动总结\_darkpy` |
| `backfill` | `enabled/start_date/end_date` | 缺失补档窗口：`true` / 空(→since_live_date) / 空(→今天) |
| `live_calendar` | `sources/danmakus_api` | 实际直播日历：`["darkpy","local","bilibili"]` / 空(跳过 danmakus) |
| `cleanup` | `delete_mp3_after_success` | `true`（删 16k 临时音频；归档 MP3 已停用，无需保留） |

> ★ **当前只有魔搭 Key**：`summarize.modelscope_api_key`（或环境变量 `MODELSCOPE_API_KEY`），国内直连、不走代理；单模型 200 次/日、RPM30。`summarize.api_key`（Gemini）已弃用、生产不读取。
> Key 绝不硬编码进代码、绝不打印明文、绝不写日志。

**模型降级链现状（2026-12-19 实测重排，Gemini 已弃用）**：`build_rotator()` 在 `use_gemini=false` 时**只返回 `MODELS_MS_ONLY`（魔搭 4 模型）**，链首 `deepseek-ai/DeepSeek-V4-Pro-0813`：
`DeepSeek-V4-Pro-0813` → `DeepSeek-V4.1-Flash-1017` → `Qwen3.8-27B` → `Qwen3.8-Flash-Next`。
Gemini key 仅留档不读；`MODELS_MIXED`（15 个混合链）只在显式 `use_gemini=true` 时作回退，生产勿开。
★ **2026-12-19 重排依据**：全量探活 38 个模型仅 8 个可用；Qwen3.5 全系（397B/122B/27B/35B-A3B）、GLM-5.2、Kimi-K3.1-Pro、MiniMax-M3、DeepSeek-V4-Flash/无日期 Pro、Step 全系、Nex-N2.5-* 均真下线或不可用，**勿加回**。DeepSeek-V4-Pro-0813 曾于 11-08 因旧提示词字数合规低被弃，12-19 用当前提示词重测达标 56% 为最高、零违规，故升为链首。
魔搭单模型 200 次/日、RPM30；退避 transient 60s / 429 300s / dead 3600s；DeepSeek 系 `thinking={"type":"disabled"}` + `max_tokens=16384`，Qwen 系 `enable_thinking=false`。
改链后必跑 `selftest_model_router.py`（H5/H6/H10/H11/H13 是链长/链首快照断言，增删模型要同步改）。

---

## 5. 状态与去重（避免重复消费 token）

`state.json` 是 agent 与自动化共用的唯一真相源：

- **本地场次**：写 `LOCAL-YYYYMMDD`（单场）或 `LOCAL-YYYYMMDD-2/-3`（同日期多场），`date` 推高一天以挡住 B站日后上传同场。
- **rec.darkpy.cn 补档场次**：写 `DARKPY-YYYYMMDD[-N]` 占位（语义同 LOCAL：`date` +1 天挡 B站、`live_date` 存真实直播日期、`done_dates` 只收一次）。
- **B站场次**：写 `BVxxxx` 条目，带 `summarize` 阶段标记。
- **`done_dates`**：已完整处理过的直播日期列表，缺失检查与 B站兜底都会跳过这些日期。
- **TXT 存在性**：`process_session` 还会查 Word 是否已有该章节（`has_section`），双重防重。

判定「已处理」：state 占位存在 **或** 对应 TXT 已存在 → 跳过。缺失检查在此基础上再加两条「已覆盖」：
Word 月度文档已有该日章节、或本地存在该日完整视频（> `backfill.min_cover_video_mb`，默认 20MB，过小视为残缺）。

---

## 6. 排障手册

| 现象 | 原因 / 处理 |
|---|---|
| dry-run 显示「录制中，跳过」 | 文件还在写（大小增长 / mtime 太新）。等录制结束、文件稳定后下次运行会自动处理。**不要手动移动或处理正在录制的文件。** |
| 某场总结残缺 / 缺后半段 | 长音频未切块导致 FunASR VAD 截断。确认 `transcribe.chunk_hours_threshold ≤ 2`，重跑该场会自动补齐（脚本按块续跑，失败场不写完成标记）。 |
| 魔搭 429 / 额度耗尽 | 单模型 200 次/日触顶。`MultiProviderRotator` 自动顺切下一模型，退避 429=300s / dead=3600s；Gemini 已弃用，不再有 Gemini 429。 |
| 压缩后原视频没删 / 压缩版没生成 | 看 `logs/errors.log`：压缩失败不动原文件（安全）；永久删除因文件被占用仍失败时保留原文件并记日志提示（原生删除绕过 os.remove 安全删除 hook，不进回收站）。 |
| B站兜底重复下了本地已处理的日期 | 看 `state.json` 的 `done_dates` 是否含该日期；根目录若仍留有原 flv，本地监测会优先处理、不会走 B站。 |
| 缺失检查报告说某天「本地缺失」但明明录了 | ① 该日视频 < `min_cover_video_mb`(20MB) 视为残缺；② 看 Word 是否有该日章节 / `done_dates` 是否收录。 |
| rec站补档下载慢 / 失败 | `darkpy.timeout/retries` 调大；断点续传 `.part` 已保留，重跑接着下。rec站文件服务端口 5143，列表走 file.php（四参数），勿直连 `/file/<目录>/`（403）。 |
| rec站合并后音频对不上 / 缺段 | `check_session` 会把时长过短/读不了的段标不完整，仍会尽力合并并告警；对不上的日期重跑会用 `.part` 续传。 |
| 合并多场被误判成一场 | 加 `local_merge.exclude_dates: ["2026-08-22"]` 显式强制不合并（别依赖阈值侥幸）。 |
| **磁盘被撑爆 / 垃圾文件堆积** | 跑 `python cleanup.py --report` 看占用、`--sweep` 清扫。每场临时占 25~30GB，靠 `cleanup` 段配置自动回收（详见下方「自动清理」）。 |
| **清理了但文件还在** | 自动化环境下 D 盘的 `os.remove` 会被安全 hook 拦截（抛 `AttributeError: 'NoneType' object has no attribute 'strip'`）。所有删除必须走 `common.force_unlink`（自动降级 PowerShell），管线脚本里禁止裸 `os.remove`。 |
| **Word 里金句变成粗体 / 有 `_下划线_` 残留** | 模型（尤其 gemini-2.5-flash）给金句套了 markdown 斜体 `“…”`，旧清理没剥单下划线 → 被判成正文。已修：`strip_md_markers()` 在判金句前统一剥除。历史文档跑 `python scripts/docx_healthcheck.py --workdir <WD> --fix` 就地纠正。 |
| **Word 里出现提示词 / 「好的，这是对输入文本…」这类话** | 模型回显了 user 消息里的说明句或输出了元话语开场白。已修：`prompt_leak_hits()` + `is_meta_line()` 双重过滤，写入侧拦截、产物侧由 `docx_healthcheck.py` 清除。 |
| **金句里的错字没被热词表纠正** | 先确认不是流程问题：`hotwords.py --audit` + 看 TXT 是否已替换（401 条规则应残留 0）。**残留 = 表里没这个词条**，属于表缺口；`docx_healthcheck.py` 会列出「原词→建议替换」清单，补进 `WORKDIR/hotwords.md` 即刻生效。注意英文原词按词边界匹配，别被 `NPC` 命中 `PC` 误导。 |

**日志位置**：`工作目录\logs\YYYY-MM-DD.log`（每日一个）+ `logs\errors.log`（错误汇总）。

### 自动清理（防磁盘被撑爆）

每跑一场临时占用 25~30GB。pipeline 在**开跑前 / 每场收尾 / 整轮结束**自动调用
`cleanup.sweep`，无需人工干预。手动执行：

```bash
python scripts/cleanup.py --report              # 只看占用，不删
python scripts/cleanup.py --sweep --dry-run     # 预演
python scripts/cleanup.py --sweep               # 真删
python scripts/cleanup.py --sweep --aggressive  # 无视保留天数清空临时类
```

- **只删**：workdir 下 `tmp/`（下载碎片、ASR 切块）、`MP3/`（16k 转写临时音频）、`logs/`、
  `backups/`、`__pycache__`、超期 `TXT/`/`SRT/`、根目录 `*.bak`、孤儿 `.lock`/`.heartbeat`。
- **绝不碰**：录播根目录的 MP4 交付件、`doc_dir` 的 Word 与 `transcript_docx.out_dir` 的逐句原文 DOCX、
  `config.json` / `state.json` / `hotwords.md`。源 FLV 仅由 `purge_*` 在 MP4 校验通过后清零删除；归档 MP3 已停用。
- `disk_guard_gb`（默认 40）：磁盘剩余低于该值时，开跑前强制清扫并在日志告警；
  清扫后仍不足会明确提示「成品太多，需人工处理」——**本模块永不自动删成品**。
- `--report` 会额外列出「已有压缩版、源视频却还在」的**可回收文件**（只报告不删除）。

---

## 7. 安全与风险红线（必须遵守）

1. **正在录制的文件绝不处理**：靠 `is_file_stable`（大小稳定 + mtime 够老）兜底，宁可跳过等下一轮。
2. **原视频的处置**（用户 2026-08-28 选定 `delete`，且 2026-10-15 起 `replace_mode` 已统一为 `delete`）：
   压缩成功且 ffprobe 校验通过后**一律直接永久删除原视频**（省空间，不进回收站、不备份、无需确认）。
   旧版 `recycle` 分支（备份+移回收站）已废弃——本机回收站会堆积过程文件导致磁盘爆满。
   **只在压缩产物校验通过后才删**，失败一律保留原文件。
   且必须用 `common.force_unlink`（降级删除），裸 `os.remove` 在 D 盘会静默失败。
3. **ffmpeg / 中文路径用原生 Windows 路径**（PowerShell / 脚本内 `subprocess` 直接传路径），避免 Git Bash 改动中文路径。
4. **长任务前台跑完再回报**：一期 5 小时录播约 15~25 分钟，别中途打断。
5. **宣称完成前必须核验产物**（月度 Word 小节 + 逐句原文 DOCX + 无损 MP4 落位 + `done_dates` 已写 + 源 FLV 已清），不轻信退出码 0；**不再要求 MP3 / 压缩片**。

### 7.1 进程被回收 / 睡死 / 断电后怎么续（2026-09-18 事故后加固）

**事故背景**：9/17、9/18 连续两天「后台进程被环境回收」，整轮零产物。根因是长任务挂在 **agent 进程树下** ——
agent 回合结束 → 宿主运行时 `lifecycle:dispose` → 整棵进程树被拆掉，跑在里面的脚本一起被 SIGTERM 杀掉。
脚本本身没坏，是**宿主回收**杀的。所以对策分两层：

**A. 被杀也不出坏产物（原子写 + 完整性门禁）**
- 所有 `os.remove` 都是陷阱 —— 本机安全 hook 会拦截（表现为静默失败或进程被终止），统一用 `common.force_unlink`。
- 合并 MP4 / 单段 remux MP4 一律**先写 `<目标>.part.mp4`**，`ffprobe` 校验时长达标 + 首尾解码后才 `os.replace` 成正式文件（MP3 / 压缩为历史留档）。
  中途被杀只会留下 `.part`，正式文件要么不存在、要么完整，**永远不会留半截**。
- **产物复用门禁**：判「已完成」不再只看「存在且体积 >1MB」，而是**MP4 时长 ≥ 源 / 分段之和 95%**（MP3 98% 为历史留档）。
  半截产物会被删掉重做，避免被当成完成品、甚至在 `delete` 模式下误删完好的源视频。
- 状态文件 `state.json` 也用原子写并留 `.bak`；主文件损坏时自动回退 `.bak`，不会因一次写坏就丢全部去重记录。

**B. 长任务搬出 agent 进程树（耐久安全网）**
- `scripts/run_scheduled.py` 是**耐久入口**：查锁 → 子进程跑 daily_pipeline → 失败重试 2 次 → 结果写 `logs/scheduled_last_run.json`。
- 用 Windows 计划任务（**Task Scheduler 服务**拉起，不是 agent 的子进程）挂它，就绕开了回收：
  `python scripts/install_scheduled_task.py --install --silent`（`--silent` 必带，见下条）
  （注册 `BiliLiveSummary_Daily`：每天 04:20 + 06:20 两次，交互式免提权；**正在跑时不强杀**。）
  查看 `install_scheduled_task.py --query`、手动触发 `... --run`、卸载 `... --remove`。
- **★ 必须配 `--silent`，否则每天会在桌面弹控制台窗口**：动作直接写 `python.exe` 时，因为它是控制台子系统程序、
  任务又以 `LogonType=Interactive` 运行，Task Scheduler 会开一个**真实可见窗口**。
  2026-11-03 排障确认的「间歇性随机弹窗」就是这个（04:20/05:20/06:20/07:20 各一次，时长 30s~数小时不等）。
  `--silent` 把动作换成 `wscript.exe //nologo scripts/silent/run_<任务名>.vbs`，
  VBS 以窗口样式 0 隐藏启动 python，并用 `WScript.Quit` 回传退出码（任务结果与原来一致，实测 `LastTaskResult=0`）。
  **VBS 必须保持纯 ASCII**：WSH 按 ANSI 读 `.vbs`，写中文工作目录会乱码失效 → 工作目录改由 `_workdir.json` 解析。
- **锁改心跳驱动**：判活要求「PID 存在 **且** 心跳新鲜（<1200s=20min）」。运行中的进程后台线程每 60s 刷锁，
  被杀后 20 分钟内即可被下一轮接管。**注意**：Windows 下 `os.kill(pid,0)` 是**纯探活、不会杀进程**（已实测），
  但 PID 复用很快，所以不能只看 PID —— 这也是必须叠心跳的原因。
- **排查顺序**：先看 `logs/scheduled_last_run.json`（计划任务那条跑得怎样）→ 再看 `WORKDIR/.daily_pipeline.stage`
  （卡在哪一阶段）→ 最后才翻 `logs/` 明细日志。看到 `.part` 文件是正常现象，说明上次被中断，下轮会重做该步。
- **模型用量汇报会落成文件（2026-11-04 新增）**：`daily_pipeline` 收尾把本轮用量写进
  `WORKDIR/logs/usage/usage_<YYYY-MM-DD_HHMMSS>.md`（每次一份，留档）和 `logs/usage/latest.md`
  （覆盖写，随时看最近一次）。**必须落文件**——计划任务已改静默启动，控制台看不见，只 `log()` 进
  `logs/YYYY-MM-DD.log` 等于没有汇报。正常完成 / Ctrl+C / 异常退出三条路径都会写。
  内容：触发方式（计划任务 or 手动）、起止时间与耗时、处理/跳过场次、逐模型 token 表、分 provider 汇总；
  若链首 `deepseek-ai/DeepSeek-V4-Pro-0813` 本次 0 次成功，会标一行「全程走降级链」。
  实现见 `scripts/usage_report.py`，管线内由 `_save_usage(locals(), 状态)` 调用。
  触发来源靠环境变量 `BLS_TRIGGER=scheduled`（`run_scheduled.py` 拉起时注入）。

> 结论：**任何「自动化没产物」先怀疑宿主回收，而不是脚本 bug**。重跑一次 `daily_pipeline.py` 就能从断点续上。

---

## 8. 代码地图（想改流程先看这里）

| 文件 | 职责 |
|---|---|
| `scripts/daily_pipeline.py` | **主编排器**：判源 → 监测 → 本地/B站 → 总结 → 原文 DOCX → 无损 MP4，含锁/断点/状态写入（MP3/压缩已停用；通用、零主播硬编码） |
| `scripts/bili_upload.py` | **B站小号自动投稿**（2026-09-26 新增）：压缩后录播（默认直接传 HEVC 副本）投稿到 B站小号；纯 requests 实现 bilibili-API-collect 全链路，复用项目 Netscape cookie，`state['uploads']` 幂等防重，H.265/体积/时长只告警；已接入 daily_pipeline「步骤 6」 |
| `scripts/scan_root_sessions`（在 daily_pipeline 内） | 根目录监测 + **全局按时间排序、间隙阈值切分场次**（跨午夜归前一场）+ 合并 + 录制中跳过；合并依赖外部命令 ffmpeg/ffprobe，缺失时显式报错并降级/跳过 |
| `scripts/transcribe.py` | FunASR 转写（带时间轴 TXT/SRT），`chunk_hours_threshold` 切块 |
| `scripts/hotwords.py` | 转写后热词替换（**固定流程「转写→热词→总结」第 2 步**）：路径相对工作目录解析、保护词占位防误伤、长词优先、原子写回；`--audit` 审计空转/冲突/危险级联 |
| `scripts/regen_gemini_v2.py` | Qwen 切块总结 + 写 Word（`process_session`，走 `model_router` 魔搭链；文件名沿用历史） |
| `scripts/summarize_gemini.py` | Word 排版底层（粗体总结、斜体金句、章节元数据、话题分隔线） |
| `scripts/mp3_export.py` | 识别专用 MP3 导出（16k/单声道/64k；**2026-11-29 起停用**，历史留档） |
| `scripts/remux_single.py` | 单段 FLV `-c copy` 转封装为同 basename MP4（不带 `_merged`，时长≥95% + 首尾解码后原子落位）；**MP4 = 完成信号** |
| `scripts/transcript_docx.py` | 每场逐句原文汇总 DOCX（步骤 2.5，热词后、AI 前；22 项自测） |
| `scripts/source_decider.py` | 实时取源判定（0=LOCAL / 2=DOWNLOAD / 3=UNKNOWN；三条 DOWNLOAD 判据；`--self-test`） |
| `scripts/rec_fetch_partial.py` | 直播进行中逐段下载已录好的 FLV（不合并、不跑管线；续传补差额、统一 FLV 修头后再合并） |
| `scripts/compress_video.py` | HEVC 压缩（本地录播 & rec站补档；`out_dir_mode` 当前用 `date_subfolder`→根/YYYY-MM-DD/；兼容 `mp4_folder`/`mp4_date_folder`(已搁置)、`next_to_source`；`replace_mode` 决定原视频处理方式） |
| `scripts/daily_pipeline._archive_bilibili_mp4` | B站录播 MP4 归档（不压缩，原样挪到 `根目录/YYYY-MM-DD/`） |
| `scripts/darkpy_rec.py` | **rec.darkpy.cn 第二备份客户端**：`fetch_index`(列表,10min缓存) → `sessions_for_date`(全局归组,跨午夜归前场) → `download_one`(Range断点续传) → `merge_flvs`(concat copy 无损优先) → `fetch_and_prepare`(一站式) |
| `scripts/live_calendar.py` | 实际直播日历：`actual_live_dates`（rec站文件/本地/B站标题/danmakus 多源并集；rec站按场次起始日） |
| `scripts/backfill.py` | **缺失检查 + 补档编排**：`analyze`(日历−已覆盖) / `stage`(本地→rec→B站) / CLI 检查与补档 |
| `scripts/download_merge.py` | B站音频下载(`download_one`) + **视频下载合并**(`download_video_one`，兜底用) |
| `scripts/fetch_latest.py` | B站合集选片逻辑（`latest_by_live_date` 等） |
| `scripts/common.py` | 配置/状态/日志/B站接口/标点清洗/数字归一 + **`force_unlink`/`force_rmtree`（强制删除，必用）** + **原子写 `atomic_write_bytes/text/json`（`.part`+fsync+`os.replace`）** + **锁基础设施 `lock_owner_alive`（PID 存在且心跳 <20min 双条件）** + `timeout_for_source`/`run_tool` |
| `scripts/cleanup.py` | **垃圾清理器**：按保留天数清扫中间产物、清孤儿下载/ASR切块、磁盘水位检查（`sweep`/`after_session`/`check_disk_guard`/`report`） |
| `scripts/run_scheduled.py` | **耐久执行入口**（2026-09-18 新增）：先查锁（复用 `common.lock_owner_alive`）→ 以**子进程**跑 daily_pipeline → 失败自动重试（默认 2 次）→ 结果落 `WORKDIR/logs/scheduled_last_run.json`。给 Windows 计划任务调，**不在 agent 进程树下，不会被环境回收株连** |
| `scripts/install_scheduled_task.py` | 计划任务管理（2026-09-18 新增）：`--install` / `--query` / `--run` / `--remove`（**标志位，非子命令**），注册 `BiliLiveSummary_Daily`（默认 04:20 + 06:20 两次，交互式免提权，正在跑时不强杀）；`--silent` 改用 `scripts/silent/*.vbs` 隐藏窗口启动（2026-11-03 新增，**排障：不加就每天弹控制台窗口**） |
| `scripts/silent/run_*.vbs` | 计划任务静默启动器（2026-11-03 新增）：`WScript.Shell.Run(cmd, 0, True)` 隐藏控制台跑 python 并回传退出码。**纯 ASCII**，工作目录由 `_workdir.json` 解析（WSH 按 ANSI 读，含中文会乱码） |
| `scripts/usage_report.py` | 模型用量汇报落盘（2026-11-04 新增）：`render(meta, usage)` 出 Markdown、`save(cfg, log, meta)` 写 `logs/usage/usage_<时间戳>.md` + `latest.md`。纯附加输出，内部异常全吞（绝不影响交付物与退出码）；`python usage_report.py` 可直接预览当前渲染效果 |
| `scripts/selftest_robustness.py` | **离线健壮性回归自测**（2026-09-18 新增，85 项）：mock HTTP 复现「忽略 Range / 截断 / 正常续传」、原子写、锁判活、docx 回退、压缩门禁、**清理器误删活锁**、**ffmpeg `.part` 输出格式推断**、**热词表解析/保护/审计/原子写**、**金句格式/异常内容过滤/文档体检**、**小号上传模块纯逻辑（[L]，2026-09-26）**等。改完关键脚本先跑它。⚠️ **必须用 `bili-archive` venv 的 python 跑**（基础 3.13.12 缺 requests/python-docx，会假失败 6 项） |
| `scripts/docx_healthcheck.py` | **Word 成品体检与修复**（2026-09-24 新增）：① 格式（金句=灰色斜体/正文=粗体）② markdown 残留 ③ 提示词回显与元话语 ④ 热词表原词回扫 ⑤ 结构提示。`--fix` 就地修复（留 `.bak`）。已接入 `daily_pipeline` 收尾步骤 4 自动执行 |
| `SKILL.md` | skill 说明（本手册的精简版，给 skill 加载器读） |

---

## 9. 新主播接入（零代码，重点）

换成**全新主播**时，按下面步骤，**不要改 skill 代码**：

1. **建工作目录**：`D:\直播自动总结`（或任意独立目录，建议按主播命名，如 `D:\新主播直播自动总结`）。
2. **生成 config**：跑 `setup.py` 向导或复制 `scripts/config.example.json` 为 `工作目录/config.json`，填入：
   - `series.mid` / `series.series_id` / `series.url`（新主播的 B站合集）
   - `local.root`（新主播本地录播根目录）
   - `summarize.streamer` / `summarize.audience`（新主播名 / 观众称呼）
   - `summarize.modelscope_api_key`（新主播用的魔搭 Key；Gemini 已弃用，无需 api_key）
   - `output.doc_dir` / `output.doc_name_pattern`（新 Word 命名，可含 `{streamer}`）
   - `darkpy.enabled` / `darkpy.room_dir`（**可选，第二备份源**）：若该主播在 rec.darkpy.cn 也有录播目录（rec站目录名通常就是 `<uid>-主播名`，岁己为 `25788785-岁己SUI`），填上并 `enabled:true`，本地缺录播时自动从 rec 补；不配则该源自动跳过，不影响原「本地→B站」功能。
   - 其余（transcribe / compress / mp3_export / local_merge / topic_separator / backfill / live_calendar）沿用默认值即可。
3. **prompt（可选）**：复制 `scripts/prompt_template.txt` → `工作目录/prompt_original.txt`，把 `{streamer}`/`{audience}` 替换或保留占位符（运行时自动替换）；并在 config 设 `summarize.prompt_path="prompt_original.txt"`。不配则脚本回退到幂等保留字面内容。
4. **hotwords（可选）**：复制 `scripts/hotwords.md` → `工作目录/hotwords.md` 填术语/歌名纠正规则，config 设 `hotwords.path="hotwords.md"`；不填则 `enabled:false` 或留空用空模板。
5. **验证**：`daily_pipeline.py --workdir "<新工作目录>" --dry-run` 确认选片正确；`backfill.py --workdir "<新工作目录>"`（不带 --fill）确认缺失检查报告正常。
6. **挂自动入口**：用 `install_scheduled_task.py --silent`（静默 VBS + Windows 计划任务）挂每日入口；**不要再建 04:00 的 WorkBuddy 自动化**，否则与计划任务构成双入口重复运行。命令一律显式带 `--workdir "<新工作目录>"`。
7. **skill 级指针（可选）**：若要让不带 `--workdir` 的调用默认指向新主播，在 `scripts/_workdir.json` 改 `workdir` 字段（⚠️ 这会影响不带参数的调用，多主播时更推荐每条命令都显式带 `--workdir`）。

> 验证清单：py_compile 五个脚本全过 → `--dry-run` 选片正确 → 真实跑一场确认 **Word + 逐句原文 DOCX + 无损 MP4** 三样齐全、`done_dates` 已写、源 FLV 已清。

---

## 10. 扩展 / 二次开发注意事项

- **加新步骤**：在 `daily_pipeline.process_video_source` 里按顺序追加，保持「转写 → 热词 → 逐句原文 DOCX → 总结 → 无损 MP4」的先后（MP3 / 压缩已停用），且每步失败不应误删已完成的产物；步骤 1.5 完整性护栏在转写之前，勿移到后面。
- **改压缩目标体积/质量**：只动 `config.json` 的 `compress.target_size_gb` / `cq`，无需改代码。
- **换模型/换 provider**：当前生产走 `model_router.build_rotator()` 的 `MODELS_MS_ONLY`（魔搭 4 模型，链首 DeepSeek-V4-Pro-0813）；Gemini 已弃用、`MODELS_MIXED` 仅显式开启时作回退。增删模型后同步 `selftest_model_router.py` 的 H5/H6/H10/H11/H13 快照断言。
- **加新主播**：见第 9 节，复制整套 config（改 `series` / `streamer` / `audience` / `doc_dir`），`setup.py` 可向导生成；**代码不需要任何改动**。
