# BiliKB 验收演示记录

日期：2026-11-29  
环境：Windows / Python 3.9.12 / DSH-IM 个人微信已配对 / 阿里云百炼 `paraformer-v2` + `qwen-plus`

> 本记录不包含 API Key、Workspace ID 或 cookies 内容。数据库位于 `data/knowledge.db`（已被 `.gitignore` 忽略）。

---

## 1. 有字幕课程（M1 → M3 → M4）

命令：

```powershell
.\.venv\Scripts\python.exe -m bilikb ingest "https://www.bilibili.com/video/BV1c4411e77t?p=1"
```

结果：

- 课程：`BV1c4411e77t` / P1 序章（7 分 07 秒）
- 字幕来源：B 站官方 `zh-CN` 字幕（WBI 签名接口）
- 转写字数 / 句数：2135 字 / 166 句
- 耗时：**15.23 秒**
- 简介：约 217 字
- 大纲：1 个一级章节 + 5 个带时间戳知识点

课程简介（节选）：

> 本课程是鱼C-小甲鱼主讲的《零基础入门学习Python》最新版序章，面向完全零编程经验的初学者……帮助学员理解 Python 在人工智能、数据分析、网络爬虫、科学计算等领域的应用价值……

知识大纲（节选）：

```text
[00:00] P1 序章
  - [00:53] 课程定位与受众说明
  - [01:28] Python 的核心优势与流行原因
  - [03:01] Python 的工业级应用场景
  - [05:03] 新版课程结构说明
  - [05:36] 教学特色：实例引导与生活化类比
```

多 P 演示：同一课程 P1–P34 已通过 `ingest` 逐 P 入库（34 个分 P，均有官方字幕与时间戳）。

---

## 2. 无字幕课程（M1 → M2 → M3 → M4）

为强制验证 ASR，临时使用 `cookies_file: ""` 的配置（不写入仓库）：

```powershell
.\.venv\Scripts\python.exe -m bilikb --config .\config.asr-demo.yaml ingest "https://www.bilibili.com/video/BV1bNCjBKE3b"
```

结果：

- 课程：`BV1bNCjBKE3b` / 4 分 22 秒
- 文本来源：`paraformer`
- 耗时：**32.52 秒**（下载音频 → getPolicy → OSS 直传 → 提交任务 → 轮询 → 立即下载结果 → qwen 总结 → 入库）
- 音频落盘：`data/audio/BV1bNCjBKE3b_p1.m4a`（2,646,947 字节）
- 简介：约 250 字；大纲：4 个一级章节，8 个知识点

另一门更长的无字幕课程：

- `BV1PY4y1L79a`（11 分 09 秒）→ Paraformer 3985 字 / 108 句 → 5 章大纲，已入库。

---

## 3. PC 端问答（M6）

命令：

```powershell
.\.venv\Scripts\python.exe -m bilikb ask "我学过什么关于行列式的性质的内容？"
```

回答（节选）：

> 你学过以下关于行列式的**五大基本性质**：
> 🔹 [03:57] 性质1：转置不变性……
> 🔹 [04:09] 性质2：行（列）互换变号……
> ……
> 参考课程：
> 1. 《10分钟快速过一遍行列式的全部知识点……》 — BV1PY4y1L79a — https://www.bilibili.com/video/BV1PY4y1L79a

回答带课程标题、BV 号、时间戳与原始链接；`qa_log` 记录 `user_id=pc`。

跨课程提问：

```powershell
.\.venv\Scripts\python.exe -m bilikb ask "我学过什么关于 Python 输入和行列式性质的内容？"
```

同时召回 `BV14w2gBREik`（Python 输入与类型转换）和 `BV1PY4y1L79a`（行列式），分别给出处。

---

## 4. 微信端问答（M5）

用户操作：

1. 在 DSH-IM 微信机器人中执行 `/workspace D:\DeepSeek工作区\BiliKB`；
2. 发送“我学过什么关于行列式性质的内容？”。

结果：

- `qa_log` 新增记录：`2026-11-29T12:55:56+08:00`，问题“学过什么关于行列式性质的内容？”，引用 `BV1PY4y1L79a`；
- 回答包含五大性质、`[03:57]`–`[06:23]` 时间戳、课程标题与 BV 号；
- 说明微信入站确实调用了本项目 `ask`/检索逻辑，而不是独立编造。

> `user_id` 当时使用默认值 `pc`；项目已更新 `AGENTS.md`，后续微信侧调用会带 `--user-id wechat`。

---

## 5. 微信主动通知（DSH-IM 官方投递）

测试：

```powershell
.\.venv\Scripts\python.exe -m bilikb wechat-test --text "哔知库通道测试：收到这条消息说明 DSH-IM 主动投递可用。"
```

结果：`sent=true`，微信收到测试消息。

后台任务通知：

```powershell
.\.venv\Scripts\python.exe -m bilikb ingest "https://www.bilibili.com/video/BV1c4411e77t?p=34" --enqueue
.\.venv\Scripts\python.exe -m bilikb worker --once
```

结果：

- 任务 `2964067d` 状态 `succeeded`；
- `data/notifications/outbox.jsonl` 记录 `status: succeeded`，并投递微信“课程处理完成，已写入本地知识库”；
- 通知按 `segment_max_chars=1800` 分段发送。

---

## 6. PC 端不受微信通道影响

使用 `wechat.enabled: false` 的临时配置执行提问：

```powershell
.\.venv\Scripts\python.exe -m bilikb --config .\config.nowechat.yaml ask "我学过什么关于异常处理的内容？"
```

回答正常返回 `BV1bNCjBKE3b` 的异常处理大纲与时间戳，说明 M1–M4/M6 不依赖 DSH-IM。

---

## 7. 自定义音频目录

将 `bilibili.audio_download_dir` 改为 `./data/audio-custom` 后执行：

```powershell
.\.venv\Scripts\python.exe scripts\bilibili_probe.py "https://www.bilibili.com/video/BV1bNCjBKE3b" --config .\config.audiodir.yaml --download-audio
```

结果：音频实际写入 `data/audio-custom/BV1bNCjBKE3b_p1.m4a`（2,646,947 字节），未写入默认 `data/audio/`。

---

## 8. 凭证安全检查

```powershell
.\.venv\Scripts\python.exe scripts\security_scan.py --include-tests
```

输出：

```text
已扫描项目文本文件（跳过 .venv/.git/音频/数据库/cookies）。
未发现明文凭证：配置、源码、文档、日志中均无 API Key / Workspace ID。
```

附加检查：

- SQLite 字节级搜索：未发现 `DASHSCOPE_API_KEY` / `WORKSPACE_ID` 值；
- 日志无 Key；启动/报错只打印变量名；
- Git 已初始化，83 个受控文件；`data/`、`cookies.txt`、`.venv/` 均未跟踪；
- `git grep` 未发现 `sk-...` / `LTAI...` 模式；
- 移除环境变量后 `ask` 退出码 2，提示缺少 `DASHSCOPE_API_KEY`、`WORKSPACE_ID`，不回显值。

---

## 9. PC 端 UI（2026-11-29 新增）

- 入口：`run_ui.py` 或双击 `启动哔知库.bat`；
- 页面：仪表盘 / 入库 / 课程库 / 问答 / 任务中心 / 设置；
- 截图与逐项验收见 `docs/UI.md`；
- UI 服务层测试 `tests/test_ui_service.py`（10 项）、UI 冒烟测试 `tests/test_ui_smoke.py`（3 项）；
- 全量测试：**109 passed, 2 skipped**；
- UI 内实测：解析 `BV14w2gBREik` → 同步入库 14.0 秒 → 课程库可查；问答页真实回答并渲染引用卡；
- UI 与 CLI/微信共享同一数据库与 `ui_service` 服务层。

---

## 10. 字幕质量问题的处理记录

测试中发现 B 站未签名的 `x/player/v2` 会间歇性返回 `ai-zh` 错配字幕（内容与课程完全无关）。项目采取以下措施：

1. 优先使用 WBI 签名的 `x/player/wbi/v2`；
2. 官方字幕优先，过滤无下载地址的条目；
3. 同一视频多条字幕按时间轴覆盖率选择；
4. 入库前用“标题相关性 + 每秒字数区间”质量闸门复核；
5. 不通过时自动回退 Paraformer，而不是写入错误字幕。

因此 `BV1PY4y1L79a`、`BV14w2gBREik` 等课程最终以 ASR 或正确官方字幕入库；`BV1c4411e77t?p=1` 使用官方 `zh-CN` 字幕，内容与视频一致。
