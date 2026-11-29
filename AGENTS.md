# BiliKB Agent 工作区说明（供 DSH / 微信会话读取）

本目录是“哔知库”项目。处理 B 站课程与知识库问答时，**优先调用本项目的 CLI**，不要自己编造课程内容。

## 固定命令

在项目根目录 `D:\DeepSeek工作区\BiliKB` 执行：

```powershell
# 统一入口：B 站链接 / 提问 / “任务状态” / “我学过什么”
# 微信会话加 --user-id wechat，便于区分来源
.\.venv\Scripts\python.exe -m bilikb ask --user-id wechat "<用户原话>"

# 只处理链接（同步）
.\.venv\Scripts\python.exe -m bilikb ingest "<B站链接>"

# 后台队列
.\.venv\Scripts\python.exe -m bilikb ingest "<B站链接>" --enqueue
.\.venv\Scripts\python.exe -m bilikb worker --once

# 任务状态 / 课程列表 / 检索
.\.venv\Scripts\python.exe -m bilikb status
.\.venv\Scripts\python.exe -m bilikb list
.\.venv\Scripts\python.exe -m bilikb search "<关键词>"
```

如果当前工作目录不是项目根目录，使用绝对路径：

```powershell
& "D:\DeepSeek工作区\BiliKB\.venv\Scripts\python.exe" -m bilikb ask --user-id wechat "<用户原话>"
```

## 行为规则

1. 用户发送 B 站链接时，先运行 `ask` 或 `ingest`，把命令的真实输出转述给用户；不要只回复“收到”。
2. 用户问“我学过什么 / 课程列表”时，运行 `list` 或 `ask`。
3. 用户问“任务状态 / 进度 / 转写好了吗”时，运行 `status`。
4. 其他课程问题运行 `ask`，回答必须保留 CLI 输出中的课程标题、BV 号/分 P 与出处。
5. 不要读取、打印或转述 `.env`、环境变量值、`data/logs` 中的凭证；不要要求用户粘贴 API Key。
6. 长任务优先使用 `--enqueue` + `worker`，完成后由 worker 主动通知或让用户查 `status`。
7. 微信回复按 DSH-IM 默认分段即可；主动通知由 `bilikb` 的 `wechat` 配置负责。

## 项目约束

- 数据库：`data/knowledge.db`（不要手动改表结构，用 CLI）。
- 音频：`data/audio/`（已在 `.gitignore`）。
- 配置：`config.yaml` 只写环境变量名，绝不写凭证值。
- 详细说明见 `README.md`。
