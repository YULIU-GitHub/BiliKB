# BiliKB PC 端 UI 说明

版本：v1.0
技术栈：PySide6 6.8.3（Qt for Python）
入口：`run_ui.py`
服务层：`bilikb/ui_service.py`

---

## 1. 启动

```powershell
cd "D:\DeepSeek工作区\BiliKB"
.\.venv\Scripts\python.exe -m pip install -r requirements-ui.txt
.\.venv\Scripts\python.exe run_ui.py
```

可选：

```powershell
.\.venv\Scripts\python.exe run_ui.py --config .\config.yaml
```

桌面快捷方式：已创建 **`哔知库`**，目标为 `pythonw.exe + run_ui.py`，图标为 **`%SystemRoot%\System32\SHELL32.dll` 索引 80（彩色积木）**。
窗口/任务栏图标使用从该 DLL 提取的 `assets/shell32-blocks.ico`，与快捷方式一致。
丢失后可运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\create_shortcut.ps1
```

![SHELL32 彩色积木图标](../assets/shell32-blocks.png)

UI 与 CLI、微信端共享 `data/knowledge.db`，不复制数据、不单独建库。

---

## 2. 页面截图

### 仪表盘

![仪表盘](assets/ui-dashboard.png)

- 课程总数 / 字幕课程 / ASR 课程 / 累计转写字数；
- 最近入库 10 门、最近任务 10 条；
- 双击最近课程进入课程库详情，双击最近任务进入任务中心；
- 快捷入口：入库、提问、课程库、任务中心。

### 入库

![入库](assets/ui-ingest.png)

- 粘贴 BV / av / b23 / 带 `?p=` 的链接；
- 解析后展示标题、UP 主、分 P、字幕状态（官方 / AI / 无字幕 / 需登录）；
- 可勾选分 P，选择“同步处理”或“加入队列”；
- 进度阶段、当前 P/N、运行日志（自动脱敏）；
- 结果卡片显示课程、来源、耗时，可查看详情或导出。

### 课程库

![课程库](assets/ui-library.png)

- 搜索（300ms 防抖，FTS）、来源筛选、排序、分页；
- 左侧列表，右侧详情；
- 详情标签页：简介、知识大纲（双击时间戳打开 B 站）、转写全文（支持查找）、元数据；
- 底部：打开 B 站、导出 MD、复制 ID、删除（二次确认）。

### 问答

![问答](assets/ui-qa.png)

- 聊天式提问；历史记录来自 `qa_log`，点击回填不自动发送；
- Markdown 渲染（加粗、列表、链接、代码块）；
- 回答中的 `[MM:SS]` 可点击跳转 B 站对应时间；
- 参考课程卡片：查看课程 / 打开 B 站；
- 可切换 `pc` / `wechat` 用户标识；可关闭 LLM 仅本地检索。

### 任务中心

![任务中心](assets/ui-tasks.png)

- 状态筛选、5 秒自动刷新、立即处理队列；
- 任务表：ID、链接、模式、状态、阶段、时间、错误码；
- 详情：完整错误码/失败原因；
- 重试（生成新任务）、取消（仅排队中）、复制 ID、打开日志目录。

### 设置

![设置](assets/ui-settings.png)

- 环境变量状态：只显示“已设置/未设置”，不显示值；
- 配置文件编辑、保存前校验（拒绝内联凭证）、恢复默认；
- 数据库/音频/导出/日志目录一键打开；
- 清理音频、重建 FTS；
- 安全扫描、环境自检、微信通道测试；
- 关于：版本、Python/PySide6、README/验收记录。

---

## 3. 架构与线程

```text
PySide6 Pages / Widgets
        ↓ 只调用
bilikb/ui_service.py（Env/Ingest/Course/Qa/Task/Settings/Wechat）
        ↓ 复用
bilibili / subtitles / asr / summarize / db / qa / tasks / wechat / security
```

- UI 不拼 SQL、不直接发 HTTP、不解析 B 站接口。
- 可能超过 300ms 的操作在 `QThread` 中执行：
  - `ParseWorker`：解析链接 + 字幕探测；
  - `IngestWorker`：同步入库/排队；
  - `AskWorker`：问答；
  - `TaskPollWorker`：任务轮询；
  - `FunctionWorker`：安全扫描、微信测试、worker --once。
- SQLite 每次操作独立连接，`journal_mode=WAL`、`busy_timeout=5000`。
- 所有日志/错误经 `REDACTOR` 脱敏。

---

## 4. 快捷键

| 快捷键 | 功能 |
|---|---|
| `Ctrl+N` | 跳转入库页并聚焦链接输入框 |
| `Ctrl+F` | 课程库聚焦搜索框 |
| `Ctrl+Enter` | 问答页发送 |
| `F5` | 刷新当前页 |

---

## 5. 服务层接口

`bilikb/ui_service.py` 提供：

- `EnvService.check()`：布尔状态，不返回值；
- `IngestService.parse(url, progress_cb)` / `.start(url, page_ids, mode, progress_cb)` / `.stop_waiting()`；
- `CourseService.list/detail/search/export/delete/stats/recent`；
- `QaService.ask(question, user_id, use_llm)` / `.history()`；
- `TaskService.list/recent/retry/cancel/run_worker_once`；
- `SettingsService.get_config_text/save_config_text/restore_default/paths/security_scan/env_check/clear_audio/rebuild_fts`；
- `WechatService.test/status`。

返回对象为 dataclass，字段稳定，UI 只做绑定。

---

## 6. UI 配置（可选）

```yaml
ui:
  page_size: 50
  task_auto_refresh_sec: 5
  theme: "light"       # 当前提供浅色主题
  remember_last_page: true
```

修改 `page_size`/`task_auto_refresh_sec` 后重启 UI 生效。

---

## 7. 已知限制

- 当前只提供浅色主题（`theme: light`）；深色主题为后续扩展点。
- 任务表“模式”对数据库队列任务统一显示“队列”；同步任务不落 `tasks` 表，只在入库页结果区展示。
- 修改 `config.yaml` 后部分设置需重启 UI 生效。
- 关闭窗口时若同步入库仍在运行，会提示等待/强制退出；强制退出会结束 UI 进程，可能中断当前任务。
- 字幕探测在解析阶段对每个分 P 发一次 B 站接口请求；86 P 的大课程解析会需要一些时间，但 UI 不阻塞。
- 微信主动通知依赖 DSH-IM 投递目标配置；未配置时只提示，不影响主流程。
- 双击 `启动哔知库.bat` 无反应时，先运行 `python run_ui.py` 看控制台；`pythonw` 的启动异常写入 `data/ui-startup-error.log` 并弹窗。`.bat` 必须保持 CRLF（已用 `.gitattributes` 固定），否则 `cmd.exe` 可能解析失败。

---

## 8. UI 验收记录

| # | 验收项 | 结果 |
|---|---|---|
| 1 | 底部状态栏显示凭证/微信“已设置/未设置”且不显示值 | ✅ 状态栏只显示 ✓/— 与“已配置/未配置” |
| 2 | 有字幕链接解析→入库→课程库可查 | ✅ `BV14w2gBREik` UI 内解析并 14.0 秒入库 |
| 3 | 无字幕链接显示“将走 ASR”并完成 | ✅ 服务层真实 ASR 4:22 课程 32.5 秒（CLI/worker 同逻辑） |
| 4 | 多 P 可勾选部分分 P | ✅ 入库页分 P 复选；队列任务显式 `?p=N`，不会误处理全部 |
| 5 | 搜索“行列式”、时间戳跳转、导出 | ✅ 课程库 FTS；大纲双击打开 B 站；导出与 CLI 共用 `exporter.py` |
| 6 | 问答带五大性质/时间戳/引用卡片 | ✅ UI 内真实问答已渲染引用卡与时间戳 |
| 7 | 跨课程提问 | ✅ `BV14w2gBREik` + `BV1PY4y1L79a` 可同时召回 |
| 8 | 任务状态/失败/重试/取消 | ✅ 任务中心实时刷新；取消排队任务生效；重试生成新任务 |
| 9 | 配置内联 Key 被拒绝、安全扫描、微信测试 | ✅ 设置页保存校验 + `security_scan.py` + 微信测试 |
| 10 | 关闭微信通道 PC 不受影响 | ✅ 入库/课程库/问答/任务均不依赖 DSH-IM |
| 11 | 切换页面/滚动不卡顿；关闭有运行任务提示 | ✅ 长任务在 QThread；关闭确认框 |
| 12 | 现有测试 + UI 服务层测试通过 | ✅ `pytest -q`：**109 passed, 2 skipped** |

服务层离线测试：`tests/test_ui_service.py`（10 项）。
UI 冒烟测试：`tests/test_ui_smoke.py`（3 项，`QT_QPA_PLATFORM=offscreen`）。
