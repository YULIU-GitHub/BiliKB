# BiliKB Agent（哔知库）

运行在 Windows 个人电脑上的**课程知识库 Agent**：发送 B 站课程链接，自动获取字幕或转写音频，生成课程简介与知识大纲，写入本地 SQLite；之后可以在 PC 端或微信里问“我学过什么”。

- 字幕优先，无字幕时：下载音频 → 阿里云百炼 OSS 临时上传 → Paraformer 转写 → LLM 总结。
- 本地 SQLite + FTS5 全文检索，零向量数据库依赖。
- PC 端（CLI / 交互式对话）与微信端共享同一套意图识别、检索与回答逻辑。
- 微信只通过已安装的 **DSH-IM** 插件接入，不实现任何非官方微信协议。

> 源码仓库：[YULIU-GitHub/BiliKB](https://github.com/YULIU-GitHub/BiliKB)（私有）

---

## 1. 能力概览

| 模块 | 能力 |
|---|---|
| M1 | 解析 BV / av / 单 P / 多 P / b23 短链；获取标题、UP 主、时长、分 P；优先官方/AI 字幕 |
| M2 | 无字幕时下载音频到配置目录；百炼 getPolicy → OSS 直传 → Paraformer 异步转写 → 轮询 → 立即落库 |
| M3 | 生成 200–400 字课程简介 + 两级知识大纲（含时间戳/分 P） |
| M4 | SQLite 课程表、问答日志、FTS5 索引、Top-K 检索、带出处回答 |
| M5 | DSH-IM 个人微信入口、1800 字符分段、任务完成/失败通知 |
| M6 | PC 端：PySide6 桌面 UI（仪表盘/入库/课程库/问答/任务/设置）+ CLI `ask` / `chat` / `list` / `search` / `status` / `worker` |

---

## 2. 架构

```text
B站 URL
  → M1 字幕存在？
      ├─ 是 → 字幕文本
      └─ 否 → M2 下载音频 → 百炼临时上传 → Paraformer 转写 → 转写文本
  → M3 LLM 生成课程简介 + 知识大纲
  → M4 写入 SQLite（FTS5）

微信提问
  → M5 DSH-IM 路由到 Harness 会话
  → 意图识别
      ├─ B站链接 → 上述完整流程
      ├─ 状态/进度 → 任务队列
      └─ 问题 → M4 FTS 召回 → LLM 回答 → 微信分段发回

PC 端提问
  → M6 与 M5 共享同一套意图识别与 M4 检索逻辑
```

---

## 3. 目录结构

```text
BiliKB/
├─ config.yaml              # 只写环境变量名，不写凭证值
├─ config.example.yaml
├─ requirements.txt
├─ pytest.ini
├─ bilikb/
│  ├─ cli.py                # PC 端命令
│  ├─ agent.py              # PC/微信共享意图识别
│  ├─ bilibili.py           # M1
│  ├─ subtitles.py          # VTT/SRT/B站 JSON/json3 解析
│  ├─ asr.py                # M2 百炼两步上传 + Paraformer
│  ├─ summarize.py          # M3
│  ├─ db.py                 # M4 SQLite + FTS5
│  ├─ qa.py                 # M4 检索问答
│  ├─ tasks.py              # 任务队列 + worker + 通知
│  ├─ wechat.py             # M5 DSH-IM 主动投递 + 分段
│  ├─ security.py           # 凭证读取、脱敏、日志
│  ├─ config.py
│  ├─ exporter.py          # 课程 Markdown 导出（CLI/UI 共用）
│  ├─ ui_service.py        # UI 服务层 Facade
│  └─ ui/                  # PySide6 桌面界面（6 个页面 + 组件 + 线程）
├─ run_ui.py                # PC 端 UI 启动脚本
├─ 启动哔知库.bat            # 双击启动（pythonw，无控制台）
├─ assets/                  # 系统图标提取件 + 原品牌图标
├─ requirements-ui.txt      # PySide6 / markdown
├─ docs/
│  ├─ DEMO.md
│  ├─ UI.md
│  └─ assets/               # UI 截图
├─ scripts/
│  ├─ check_env.py
│  ├─ paraformer_smoke.py   # M2 真实联调
│  ├─ bilibili_probe.py     # B站链路探测
│  ├─ security_scan.py      # 凭证泄漏扫描
│  ├─ set_env.ps1           # 安全设置用户环境变量
│  ├─ make_icon.py          # 生成品牌图标（Pillow，开发用）
│  └─ create_shortcut.ps1   # 创建桌面快捷方式
├─ tests/                   # 109 项离线测试（含 UI 服务层/冒烟）
├─ data/                    # 数据库、音频、日志（已 gitignore）
└─ AGENTS.md                # 给 DSH/微信会话的项目说明
```

---

## 4. 环境要求

- Windows 10/11
- Python 3.9+（推荐 3.10+；本机验证使用 3.9.12）
- 已部署 DeepSeek Harness，且已安装 DSH-IM 并完成个人微信配对
- 已开通阿里云百炼（华北2 北京）
- 无需 ffmpeg：音频直接下载为 m4a，Paraformer 支持该格式

---

## 5. 安装

```powershell
# 如果从 GitHub 克隆（私有仓库需要先登录 GitHub）
git clone https://github.com/YULIU-GitHub/BiliKB.git
cd BiliKB

python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

依赖：`requests`、`PyYAML`、`yt-dlp`、`dashscope`、`jieba`。`dashscope` 用于环境校验/兼容，实际转写走本文实现的显式两步 HTTP 流程。

PC 端桌面 UI 依赖单独安装，避免污染 CLI 环境：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-ui.txt
```

---

## 6. 凭证轮换与配置（重要）

### 6.1 为什么必须轮换

旧 DashScope API Key 已在对话中明文出现，视为已泄露。请在阿里云百炼控制台：

1. 删除旧 Key；
2. 创建新 Key；
3. **不要把新 Key 发到聊天、文档、Git 或 `config.yaml`**。

### 6.2 安全写入环境变量

在项目根目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\set_env.ps1
```

脚本会以不回显方式提示输入：

- `DASHSCOPE_API_KEY`：新 Key；
- `WORKSPACE_ID`：百炼业务空间 ID。

只写入**当前用户**环境变量，不写仓库、不写日志。可选：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\set_env.ps1 -AlsoWeChat
```

同时设置 `DSH_IM_BOT_ID` / `DSH_IM_TARGET_ID`，用于微信主动通知。

> 程序在进程环境变量缺失时，会回退读取 Windows 用户/系统级 `Environment`，因此设置后通常无需重启 DSH。若仍提示缺失，请重新打开终端或重启 DSH。

### 6.3 配置只写环境变量名

`config.yaml` 中只有：

```yaml
asr:
  api_key_env: "DASHSCOPE_API_KEY"
  workspace_id_env: "WORKSPACE_ID"
```

加载配置时会静态扫描；一旦发现 `api_key: sk-...` 之类的内联凭证会**拒绝启动**。启动/报错只提示变量名，不打印值。

### 6.4 校验

```powershell
.\.venv\Scripts\python.exe -m bilikb env-check
```

输出只显示“已设置 / 未设置”。缺变量时退出码为 2，并提示缺少哪个变量。

---

## 7. 配置说明

```yaml
app:
  data_dir: "./data"
  db_path: "./data/knowledge.db"
  log_dir: "./data/logs"
  log_level: "INFO"
  ingest_mode: "sync"        # sync 直接处理；queue 入队后由 worker 处理

bilibili:
  prefer_subtitle_lang: ["zh-Hans", "zh-CN", "ai-zh"]
  audio_download_dir: "./data/audio"
  cookies_file: ""            # 可选，Netscape cookies.txt
  max_pages: 50
  # 字幕质量闸门：相对时长过短/过长的字幕会回退 ASR，避免错配字幕入库
  min_subtitle_chars_per_sec: 1.2
  max_subtitle_chars_per_sec: 8.0

asr:
  provider: "aliyun_paraformer"
  model: "paraformer-v2"
  api_key_env: "DASHSCOPE_API_KEY"
  workspace_id_env: "WORKSPACE_ID"
  region: "cn-beijing"
  audio_download_dir: "./data/audio"
  language_hints: ["zh", "en"]
  upload_timeout_sec: 300
  poll_interval_sec: 5
  max_poll_sec: 3600
  upload_retries: 2
  base_url: "https://dashscope.aliyuncs.com"

llm:
  provider: "dashscope"
  model: "qwen-plus"
  api_key_env: "DASHSCOPE_API_KEY"
  workspace_id_env: "WORKSPACE_ID"
  base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1"
  summary_max_chars: 400
  outline_max_depth: 2
  qa_top_k: 5
  timeout_sec: 120
  max_input_chars: 60000
  temperature: 0.3
  max_retries: 3

wechat:
  enabled: true
  segment_max_chars: 1800
  notify_on_task_complete: true
  delivery_base_url: ""       # 留空读取 DSH_WEB_URL
  bot_id_env: "DSH_IM_BOT_ID"
  target_id_env: "DSH_IM_TARGET_ID"

ui:
  page_size: 50
  task_auto_refresh_sec: 5
  theme: "light"
  remember_last_page: true
```

- 相对路径按 `config.yaml` 所在目录解析。
- 字幕语言优先级可按需调整。
- `llm.model` 默认 `qwen-plus`，可换成百炼中已开通的 Qwen 模型。

---

## 8. 快速开始

### 8.1 初始化

```powershell
.\.venv\Scripts\python.exe -m bilikb env-check
.\.venv\Scripts\python.exe -m bilikb init-db
```

### 8.2 B 站链路探测（不调用 LLM）

```powershell
.\.venv\Scripts\python.exe scripts\bilibili_probe.py `
  "https://www.bilibili.com/video/BV1GJ411x7h7" --download-audio
```

会打印标题/UP 主/分 P、字幕是否可用、音频落盘路径。

### 8.3 入库

```powershell
# 同步处理：字幕优先，无字幕自动转写
.\.venv\Scripts\python.exe -m bilikb ingest "https://www.bilibili.com/video/BV..."

# 只处理第 2 个分 P
.\.venv\Scripts\python.exe -m bilikb ingest "https://www.bilibili.com/video/BV...?p=2"

# 后台队列
.\.venv\Scripts\python.exe -m bilikb ingest "https://www.bilibili.com/video/BV..." --enqueue
.\.venv\Scripts\python.exe -m bilikb worker --once
```

多 P 链接未指定 `p` 时，会依次处理所有分 P（受 `max_pages` 限制）；每个分 P 都是独立课程记录。

### 8.4 有字幕课程需要 cookies

B 站现在通常要求登录后才返回字幕（接口会返回 `need_login_subtitle=true`）。程序会：
1. 优先调用带 **WBI 签名** 的 `x/player/wbi/v2` 接口（登录后可稳定返回官方字幕）；
2. 只使用官方字幕（`type=0` 或非 `ai-` 语言）参与优先选择；
3. 对同一视频的多条字幕下载后按**时间轴覆盖率**选最完整的一条；
4. 再用“标题相关性 + 字数/时长区间”质量闸门复核，异常时回退 ASR，避免把错配字幕写进知识库。

请使用浏览器扩展导出 **Netscape 格式** 的 `cookies.txt`（在已登录 B 站的情况下导出），放到例如：

```text
D:\DeepSeek工作区\BiliKB\data\cookies.txt
```

然后修改 `config.yaml`：

```yaml
bilibili:
  cookies_file: "./data/cookies.txt"
```

`data/` 已在 `.gitignore` 中，cookies 不会进入 Git。没有 cookies 时会自动回退到音频转写。

### 8.5 提问

```powershell
# 单次提问
.\.venv\Scripts\python.exe -m bilikb ask "我学过什么关于线性代数的内容"

# PC 端交互式对话（与微信共享逻辑）
.\.venv\Scripts\python.exe -m bilikb chat

# 课程列表 / 检索 / 详情
.\.venv\Scripts\python.exe -m bilikb list
.\.venv\Scripts\python.exe -m bilikb search "行列式"
.\.venv\Scripts\python.exe -m bilikb show BV1xxxxxxxxx
.\.venv\Scripts\python.exe -m bilikb status
.\.venv\Scripts\python.exe -m bilikb stats
```

回答会带“参考课程”区，包含课程标题、BV 号/分 P 与原始链接。若 LLM 暂时不可用，会退化为本地检索结果，仍带出处。

### 8.6 导出

```powershell
.\.venv\Scripts\python.exe -m bilikb export BV1xxxxxxxxx
# 默认输出 data/exports/<课程ID>.md
```

### 8.7 PC 端桌面 UI（PySide6）

无需 PowerShell，双击/命令行启动桌面窗口：

```powershell
cd "D:\DeepSeek工作区\BiliKB"
.\.venv\Scripts\python.exe -m pip install -r requirements-ui.txt
.\.venv\Scripts\python.exe run_ui.py
# 或指定配置
.\.venv\Scripts\python.exe run_ui.py --config .\config.yaml
```

装好依赖后也可以直接双击项目根目录的 **`启动哔知库.bat`**（用 `pythonw.exe` 启动，不弹 PowerShell 窗口）。

**桌面快捷方式与图标**

- 桌面已创建 **`哔知库`** 快捷方式，直接双击即可；
- 快捷方式图标：**`%SystemRoot%\System32\SHELL32.dll` 索引 80**（彩色积木图标）；
- 窗口/任务栏图标：从该 DLL 提取的 `assets/shell32-blocks.ico` / `.png`；
- 快捷方式目标：`.venv\Scripts\pythonw.exe`，参数：`"D:\DeepSeek工作区\BiliKB\run_ui.py"`，工作目录：项目根目录；
- 如果桌面快捷方式丢失，重新运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\create_shortcut.ps1
# 可选：-Name "哔知库" -Desktop "C:\Users\...\Desktop"
```

- 如需换成 SHELL32.dll 的其他图标，修改 `scripts\create_shortcut.ps1` 里的 `$IconIndex`（当前为 `80`，彩色积木），重新运行脚本；
- 原品牌图标仍保留在 `assets/bilikb.ico` / `bilikb-icon.png`，可用 `python scripts\make_icon.py` 重新生成。

图标同时作为 Qt 窗口/任务栏图标加载（使用从 SHELL32.dll 提取的 `shell32-blocks.ico`），保证桌面快捷方式与任务栏图标一致。

界面包含六个页面：

| 页面 | 功能 |
|---|---|
| 仪表盘 | 课程/字数统计、最近课程、最近任务、快捷入口 |
| 入库 | 粘贴链接、解析分 P、字幕状态、同步/队列入库、实时进度与结果卡片 |
| 课程库 | FTS 搜索、来源筛选、排序、分页、简介/大纲/转写/元数据、导出/删除 |
| 问答 | 聊天式提问、Markdown、时间戳跳转、引用课程卡片、历史记录 |
| 任务中心 | 队列状态、自动刷新、失败原因、重试、取消、立即处理 |
| 设置 | 环境变量状态（只读）、配置编辑与校验、目录、安全扫描、微信测试 |

UI 与 CLI、微信端共享同一 SQLite 与同一服务逻辑；UI 不直接拼 SQL/发 HTTP，统一调用 `bilikb/ui_service.py`。完整截图、快捷键与验收记录见 [docs/UI.md](docs/UI.md)。

关闭窗口时如果有同步入库仍在运行，会弹出“等待完成 / 强制退出 / 取消”确认。

---

## 9. 微信接入（DSH-IM）

### 9.1 入站：在微信里发消息

1. DSH-IM 已完成个人微信配对（本项目环境已确认存在 `p2p:...@im.wechat` 绑定）。
2. 在 DSH-IM 的机器人设置中，把该微信机器人的**工作目录**设置为：

   ```text
   D:\DeepSeek工作区\BiliKB
   ```

   这样微信会话会读取项目根目录的 `AGENTS.md`，按其中命令调用 `bilikb`。
3. 手机微信私聊机器人，发送 B 站链接或问题。

`AGENTS.md` 已规定：链接 → `ask`/`ingest`；提问 → `ask`；“我学过什么” → `list`；“任务状态” → `status`。不要把 API Key 发给机器人。

### 9.2 出站：长任务主动通知（可选）

DSH-IM 的主动投递接口为：

```text
POST http://127.0.0.1:<DSH Web 端口>/api/dsh-im/delivery/messages
{"botId":"...","targetId":"...","text":"..."}
```

在 DSH-IM 设置页为个人微信添加一个**投递目标**，然后设置：

```powershell
# botId 形如 wx_...（DSH-IM 微信机器人 ID）
[Environment]::SetEnvironmentVariable("DSH_IM_BOT_ID", "wx_...", "User")
[Environment]::SetEnvironmentVariable("DSH_IM_TARGET_ID", "<设置页里的 targetId>", "User")
```

若 `DSH_WEB_URL` 不在当前进程环境里，在 `config.yaml` 填：

```yaml
wechat:
  delivery_base_url: "http://127.0.0.1:53415"
```

测试：

```powershell
.\.venv\Scripts\python.exe -m bilikb wechat-test --text "哔知库微信通道测试"
```

发送成功返回“已发送”。未配置时只提示，不影响主流程；任务通知同时写入 `data/notifications/outbox.jsonl`，便于排查/重发。

> 本项目只使用 DSH-IM 官方接口，不实现个人微信 Hook、协议破解或任何非官方通道。电脑关机/休眠时微信入口不可用，属预期行为。

---

## 10. 数据与检索

数据库默认 `data/knowledge.db`，核心表：

- `courses`：课程元数据、转写文本、简介、大纲、时间戳；
- `qa_log`：提问、回答、引用课程 ID；
- `tasks`：入库任务状态/阶段/错误码；
- `courses_fts`：FTS5 虚拟表，对标题、简介、大纲、转写文本做中文逐字索引。

中文检索采用“逐字切分 + 连续短语”策略，`我学过什么关于线性代数的内容` 会先抽取检索词（线性 / 代数），再用 FTS5 MATCH 召回，按命中词数与 bm25 排序；FTS 异常时自动退化为 LIKE，保证问答不整体失败。

---

## 11. 错误处理

| 场景 | 行为 |
|---|---|
| 环境变量缺失 | 明确提示缺少哪个变量，退出码 2，不调用 API、不打印值 |
| 无字幕且音频下载失败 | 报错并记录原因，不写入半成品课程 |
| 百炼临时上传失败 | 重试 2 次（1s、2s 指数退避）；仍失败提示“临时存储不可用，请稍后重试或改用 PC 端” |
| Paraformer FAILED | 保存任务状态与错误码，通知失败原因 |
| `oss://` 过期 | 不缓存 URL，每次转写重新上传 |
| 转写结果 24h 过期 | 任务成功后立即下载并写入 SQLite |
| 微信消息超长 | 按 `segment_max_chars`（默认 1800）分段 |
| DSH-IM 不可用 | 手机端降级；M1–M4/M6 不受影响 |
| 日志/错误含敏感信息 | 统一过滤器 + 正则脱敏，禁止输出 Key/Workspace ID |

任务失败不会写课程记录；多 P 场景下已成功的分 P 保留，任务信息会注明“部分失败”。

---

## 12. 验收自测清单

| # | 验收项 | 命令 / 检查 |
|---|---|---|
| 1 | 有字幕课程 2 分钟内产出简介+大纲并入库 | 配置 cookies 后 `python -m bilikb ingest "<链接>"`，再 `show <ID>` |
| 2 | 无字幕 ≤10 分钟课程全自动 | `python -m bilikb ingest "<链接>"`，观察 `status` 与 `data/audio/` |
| 3 | 微信问“我学过什么关于 XXX” | 手机微信发送；应返回带课程标题/BV/时间戳的回答 |
| 4 | PC 端同样提问结果一致 | `python -m bilikb ask "我学过什么关于 XXX 的内容"` |
| 5 | 关闭微信通道 PC 不受影响 | `wechat.enabled: false` 后 `ask`/`list` 正常 |
| 6 | 音频下载到配置目录 | 修改 `bilibili.audio_download_dir`，确认文件落盘 |
| 7 | 超过 24h 仍可读转写/总结 | `show <ID> --transcript`（数据在 SQLite，不依赖临时 URL） |
| 8 | 全项目无明文 Key、日志不出现值 | `python scripts/security_scan.py`；`env-check` 输出无值 |
| 9 | 删除环境变量后明确提示 | 新终端执行 `ingest`，应提示缺少 `DASHSCOPE_API_KEY`/`WORKSPACE_ID` |

### 12.1 本机真实验收记录（2026-11-29）

| 项目 | 结果 |
|---|---|
| 有字幕课程 | `BV1c4411e77t?p=1`（P1 序章，7:07），官方 `zh-CN` 字幕 2135 字/166 句，**15.23 秒**完成简介+大纲+入库 |
| 无字幕课程 | `BV1bNCjBKE3b`（4:22，临时关闭 cookies 强制 ASR），**32.52 秒**完成下载→上传→转写→总结→入库 |
| 无字幕课程（长） | `BV1PY4y1L79a`（11:09），Paraformer 3985 字/108 句，5 章大纲 |
| 多 P 演示库 | `BV1c4411e77t` 的 P1–P34 共 34 个分 P，均为官方字幕并带时间戳 |
| 知识库规模 | 37 门课程（35 门字幕、2 门 Paraformer），约 9.7 万字转写，SQLite 约 1.8 MB |
| PC 问答 | “我学过什么关于行列式的性质” 返回五大性质及 `[03:57]`–`[06:23]` 时间戳与 BV 号 |
| 跨课程问答 | “Python 输入和行列式性质” 同时召回两门课并分别给出处 |
| 微信入站 | 微信会话已切换到本项目工作区；`qa_log` 记录了 12:55 的“行列式性质”问答，回答带 BV/时间戳 |
| 微信主动投递 | `wechat-test` 返回 `sent=true`；worker 完成 P34 后写入通知 outbox 并投递 |
| 凭证安全 | `security_scan.py` 通过；SQLite 字节级检查未发现 Key/Workspace ID；日志无值 |
| 缺变量提示 | 显式移除环境变量后 `ask` 退出码 2，提示缺少变量名，不回显值 |

M2 真实联调可单独运行：

```powershell
.\.venv\Scripts\python.exe scripts\paraformer_smoke.py --audio .\data\audio\demo.m4a
# 或
.\.venv\Scripts\python.exe scripts\paraformer_smoke.py --url "<公开音频URL>"
```

成功后会打印 task_id、字数、句数，并把结果立即写入 `data/smoke/paraformer-*.json`。

---

## 13. 凭证安全检查

```powershell
.\.venv\Scripts\python.exe scripts\security_scan.py
```

扫描范围：配置、源码、脚本、README、日志、通知 outbox；跳过 `.venv`、`.git`、音频、数据库和测试假值（可用 `--include-tests` 连测试一起扫）。

预期输出：

```text
未发现明文凭证：配置、源码、文档、日志中均无 API Key / Workspace ID。
```

额外保障：

- 配置加载拒绝内联凭证；
- 所有日志 handler 挂载脱敏过滤器；
- 异常信息统一 `REDACTOR.redact()`；
- `requirements`/`config` 中无具体值；
- `.gitignore` 覆盖 `data/`、`*.db`、`cookies.txt`、`.env`；
- 本地 Git 仓库已初始化并提交 92 个受控文件；`git grep` 扫描不到 API Key 模式，`data/`、`cookies.txt`、`.venv` 均未被跟踪。

---

## 14. 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

当前离线测试 **109 项全部通过**（另有 2 项真实网络/百炼集成测试默认跳过），覆盖：

- 配置/凭证缺失/脱敏/日志过滤/内联密钥拒绝；
- FTS5 中文检索、Top-K、更新/删除、任务队列；
- VTT/SRT/B站 JSON/json3/Paraformer 结果解析；
- 百炼两步上传、`X-DashScope-OssResourceResolve: enable`、重试退避、FAILED/超时、结果立即下载；
- LLM JSON 解析/重试/错误；
- 总结字段归一化、时间戳、简介截断；
- 带出处问答、无命中、LLM 降级；
- 1800 字符分段、DSH-IM 投递成功/失败/未配置；
- 字幕路径、音频路径、失败不落库、worker 成功/失败；
- PC/微信共享意图识别；
- UI 服务层：课程库分页/详情/导出、解析预览、同步进度、队列 `?p=N`、任务取消/重试、本地问答；
- UI 冒烟：六页面导航、课程详情、问答历史、Markdown/时间戳渲染；
- CLI 环境检查缺变量时退出码 2 且不泄露值。

真实网络/百炼联调需凭证，可运行：

```powershell
$env:BILIKB_RUN_INTEGRATION = "1"
.\.venv\Scripts\python.exe -m pytest -q -m integration
```

---

## 15. 常见问题

**Q：`env-check` 说未设置，但我刚设置了？**  
关闭并重新打开终端；DSH 常驻进程可能需要重启。程序也会回退读取 Windows 用户级环境变量。

**Q：字幕一直不可用？**  
B 站字幕接口现在普遍要求登录。导出 `cookies.txt` 并配置 `bilibili.cookies_file`。程序会优先使用带 WBI 签名的官方字幕接口，并在多条字幕中按时间轴覆盖率选择；若字幕过短/过长/与标题明显不匹配，会自动回退音频转写，而不是把错配字幕写进知识库。

**Q：没有 ffmpeg 能转写吗？**  
可以。音频以 m4a 下载，Paraformer 支持；不需要本地转码。

**Q：`oss://` URL 会保存吗？**  
不会。每次转写重新 getPolicy/上传，任务成功后立即下载结果并写 SQLite。

**Q：双击 `启动哔知库.bat` 没反应？**<br>
先在项目目录用控制台运行 `.\.venv\Scripts\python.exe run_ui.py`，可直接看到报错。若使用 `pythonw`，启动异常会写入 `data/ui-startup-error.log` 并弹出 Windows 错误框。常见原因：未安装 `requirements-ui.txt`、`.venv` 被移动/重建、项目路径变化。批处理已使用 CRLF 并通过 `.gitattributes` 固定，避免 `cmd.exe` 解析问题。

**Q：微信没有收到主动通知？**  
确认 DSH-IM 已添加投递目标、`DSH_IM_BOT_ID`/`DSH_IM_TARGET_ID` 已设置、DSH 在运行；用 `wechat-test` 排查。任务通知也写在 `data/notifications/outbox.jsonl`。

**Q：换电脑/重装？**  
复制项目 + `data/`，重新设置环境变量并安装依赖；数据库是单文件 SQLite。

---

## 16. 已知限制

- 不实现非 DSH-IM 的个人微信协议；电脑离线时微信不可用。
- 不保证 B 站所有视频都能下载（版权/地区/登录限制）。
- 字幕语言优先级按配置；无匹配语言或质量闸门不通过时回退音频转写。
- B 站 `player/v2` 在某些登录态下会随机返回 ai-zh 错配字幕；本项目通过 WBI 签名、官方字幕优先、时间轴覆盖率与标题/时长闸门规避，但无法保证 B 站侧数据永远正确。若发现某门课字幕明显不符，删除该课程后强制走 ASR 即可。
- 多 P 链接未带 `?p=` 时会处理全部分 P（受 `max_pages` 限制）；想只处理 P1 请使用 `?p=1`。
- 初期不引入向量检索；FTS5 对同义改写/语义近似的召回有限。
- 课程内容仅用于个人学习整理，请遵守 B 站及原作者版权要求。
- 百炼临时存储/结果 URL 有时效；本项目已通过“立即下载 + 不缓存”规避。

---

## 17. 许可与声明

本项目仅用于个人学习知识管理，不对 B 站视频内容做二次分发。使用前请确认已获得相应课程的观看/整理权限，并遵守阿里云百炼服务条款。
