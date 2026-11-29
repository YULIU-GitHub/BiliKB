"""CLI 入口：环境检查、入库、问答、任务队列、微信测试。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Optional

from . import __version__
from .agent import AgentService, format_course_list
from .bilibili import BilibiliClient, parse_bilibili_url
from .config import Config, credential_env_names, load_config
from .db import Database
from .errors import BiliKBError, ConfigError, MissingCredentialError
from .llm import LLMClient
from .pipeline import IngestService, format_ingest_summary
from .qa import QAService
from .security import (
    REDACTOR,
    env_status,
    load_credentials,
    setup_logging,
)
from .summarize import Summarizer
from .tasks import Notifier, TaskQueue, Worker, format_task_detail, format_task_list
from .utils import ensure_utf8_console, format_duration, json_dumps
from .wechat import WeChatDelivery, segment_text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bilikb",
        description="哔知库：把 B 站课程整理成本地知识库，并支持 PC/微信提问。",
    )
    parser.add_argument("--config", default="", help="配置文件路径（默认 ./config.yaml）")
    parser.add_argument("--verbose", action="store_true", help="输出调试日志")
    parser.add_argument("--version", action="version", version=f"BiliKB {__version__}")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("env-check", help="检查环境变量与依赖（不打印凭证值）")
    sub.add_parser("init-db", help="初始化 SQLite 数据库")
    sub.add_parser("stats", help="查看知识库统计")

    ingest = sub.add_parser("ingest", help="处理 B 站课程链接")
    ingest.add_argument("url", help="B 站视频链接 / BV 号")
    ingest.add_argument("--page", type=int, default=0, help="只处理指定分 P")
    ingest.add_argument("--enqueue", action="store_true", help="加入后台队列而不是同步处理")

    ask = sub.add_parser("ask", help="向知识库提问，或粘贴 B 站链接触发入库")
    ask.add_argument("question", nargs="+", help="问题或 B 站链接")
    ask.add_argument("--user-id", default="pc", help="用户标识（微信侧可填 openid）")
    ask.add_argument("--queue", action="store_true", help="遇到链接时加入后台队列")

    chat = sub.add_parser("chat", help="PC 端交互式对话（与微信共享同一逻辑）")
    chat.add_argument("--user-id", default="pc", help="用户标识")

    list_cmd = sub.add_parser("list", help="列出已入库课程")
    list_cmd.add_argument("--limit", type=int, default=20)
    list_cmd.add_argument("--json", action="store_true")

    show = sub.add_parser("show", help="查看一门课程的详情")
    show.add_argument("course_id")
    show.add_argument("--json", action="store_true")
    show.add_argument("--transcript", action="store_true", help="同时输出转写全文")

    search = sub.add_parser("search", help="只做本地检索，不调用 LLM")
    search.add_argument("query", nargs="+")
    search.add_argument("--top-k", type=int, default=5)
    search.add_argument("--json", action="store_true")

    status = sub.add_parser("status", help="查看任务状态")
    status.add_argument("--task-id", default="", help="查看单个任务")
    status.add_argument("--limit", type=int, default=10)

    worker = sub.add_parser("worker", help="运行后台任务 worker")
    worker.add_argument("--once", action="store_true", help="只处理一个任务后退出")
    worker.add_argument("--poll-interval", type=float, default=2.0)

    wechat_test = sub.add_parser("wechat-test", help="测试 DSH-IM 微信主动投递")
    wechat_test.add_argument("--text", default="哔知库微信通道测试：收到这条消息说明 DSH-IM 主动投递可用。")

    export = sub.add_parser("export", help="把课程导出为 Markdown")
    export.add_argument("course_id")
    export.add_argument("--output", default="", help="输出文件路径")

    delete = sub.add_parser("delete", help="删除一门课程")
    delete.add_argument("course_id")
    delete.add_argument("--yes", action="store_true")

    return parser


def _load(args) -> Config:
    path = Path(args.config) if args.config else None
    return load_config(path)


def _print_line(text: str = "") -> None:
    print(text)


def _credentials_for(config: Config, *, require_workspace: bool = True):
    api_env = config.asr.api_key_env or config.llm.api_key_env
    ws_env = config.asr.workspace_id_env or config.llm.workspace_id_env
    return load_credentials(api_env, ws_env, require_workspace=require_workspace)


def _build_services(config: Config, db: Database, *, need_asr: bool = True, logger=None):
    credentials = _credentials_for(config)
    bilibili = BilibiliClient(config)
    llm = LLMClient(config, credentials)
    summarizer = Summarizer(config, llm)
    asr = None
    if need_asr:
        from .asr import ParaformerClient

        asr = ParaformerClient(config, credentials)
    ingest = IngestService(config, db, bilibili, summarizer, asr=asr, logger=logger)
    qa = QAService(config, db, llm)
    queue = TaskQueue(db, config)
    delivery = WeChatDelivery(config)
    notifier = Notifier(config, delivery=delivery, logger=logger)
    agent = AgentService(config, db, ingest, qa, task_queue=queue, logger=logger)
    return {
        "credentials": credentials,
        "bilibili": bilibili,
        "llm": llm,
        "summarizer": summarizer,
        "asr": asr,
        "ingest": ingest,
        "qa": qa,
        "queue": queue,
        "delivery": delivery,
        "notifier": notifier,
        "agent": agent,
    }


def cmd_env_check(config: Config) -> int:
    api_env, ws_env = credential_env_names(config)
    print("BiliKB 环境检查（只显示是否设置，不显示值）")
    print(f"配置文件：{config.path}")
    print(f"数据目录：{config.app.data_dir}")
    print(f"数据库：{config.app.db_path}")
    print(f"音频目录：{config.bilibili.audio_download_dir}")
    print(f"字幕语言优先级：{', '.join(config.bilibili.prefer_subtitle_lang)}")
    print("")
    print("环境变量：")
    missing = []
    for name, present in env_status([api_env, ws_env, config.wechat.bot_id_env, config.wechat.target_id_env]):
        print(f"  {name}: {'已设置' if present else '未设置'}")
        if name in (api_env, ws_env) and not present:
            missing.append(name)
    print("")
    try:
        import yt_dlp  # noqa: F401

        print("依赖 yt-dlp：已安装")
    except ImportError:
        print("依赖 yt-dlp：未安装")
    try:
        import dashscope  # noqa: F401

        print("依赖 dashscope：已安装")
    except ImportError:
        print("依赖 dashscope：未安装")

    delivery = WeChatDelivery(config)
    print(delivery.describe())
    if config.bilibili.cookies_file:
        cookie = Path(config.bilibili.cookies_file)
        print(f"B 站 cookies：{'存在' if cookie.exists() else '不存在'}（{cookie}）")
    else:
        print("B 站 cookies：未配置（无登录字幕时可用音频转写兜底）")
    print("")
    if missing:
        print("缺少必要环境变量：" + "、".join(missing))
        print("请通过系统环境变量设置后重新打开终端；不要把密钥粘贴到聊天或写入配置文件。")
        return 2
    print("必要环境变量已就绪。")
    return 0


def cmd_ingest(config: Config, args) -> int:
    db = Database(config.app.db_path)
    db.init()
    if args.enqueue:
        queue = TaskQueue(db, config)
        task = queue.enqueue(args.url)
        print(f"已加入队列：{task.id}")
        print("启动 worker：python -m bilikb worker --once（或 --loop）")
        return 0
    services = _build_services(config, db, need_asr=True)
    try:
        result = services["ingest"].ingest_url(args.url, page=args.page or None)
    except BiliKBError as exc:
        print(REDACTOR.redact(str(exc)), file=sys.stderr)
        return 3
    print(format_ingest_summary(result))
    if result.errors:
        return 4
    return 0


def cmd_ask(config: Config, args) -> int:
    db = Database(config.app.db_path)
    db.init()
    services = _build_services(config, db, need_asr=True)
    text = " ".join(args.question)
    reply = services["agent"].handle(text, user_id=args.user_id, prefer_queue=args.queue)
    print(reply.text)
    return 0 if reply.kind != "error" else 3


def cmd_chat(config: Config, args) -> int:
    db = Database(config.app.db_path)
    db.init()
    services = _build_services(config, db, need_asr=True)
    agent = services["agent"]
    print("BiliKB PC 端对话。输入 B 站链接可直接入库；输入 /quit 退出。")
    while True:
        try:
            text = input("\n你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("")
            break
        if not text:
            continue
        if text in ("/quit", "/exit", "exit", "quit"):
            break
        reply = agent.handle(text, user_id=args.user_id)
        print("\n哔知库> " + reply.text)
    return 0


def cmd_list(config: Config, args) -> int:
    db = Database(config.app.db_path)
    db.init()
    courses = db.list_courses(limit=args.limit)
    if args.json:
        print(json_dumps([course.to_dict() for course in courses], indent=2))
    else:
        print(format_course_list(courses))
    return 0


def cmd_show(config: Config, args) -> int:
    db = Database(config.app.db_path)
    db.init()
    course = db.get_course(args.course_id)
    if not course:
        print(f"找不到课程：{args.course_id}", file=sys.stderr)
        return 4
    if args.json:
        print(json_dumps(course.to_dict(include_transcript=args.transcript), indent=2))
        return 0
    print(f"《{course.title}》")
    print(f"ID：{course.id}｜BV：{course.bvid}｜P{course.page}")
    print(f"UP 主：{course.uploader}｜时长：{format_duration(course.duration_sec)}")
    print(f"文本来源：{course.transcript_source}（{course.transcript_language or '未知'}）")
    print(f"来源链接：{course.source_url}")
    print(f"入库时间：{course.created_at}｜更新时间：{course.updated_at}")
    if course.notes:
        print("质量提示：" + "、".join(course.notes))
    print("\n【课程简介】\n" + course.summary)
    print("\n【知识大纲】\n" + (course.outline_text() or "（无）"))
    if args.transcript:
        print("\n【转写全文】\n" + course.transcript_text)
    return 0


def cmd_search(config: Config, args) -> int:
    db = Database(config.app.db_path)
    db.init()
    query = " ".join(args.query)
    hits = db.search_courses(query, top_k=args.top_k)
    if args.json:
        print(
            json_dumps(
                [
                    {
                        "course_id": hit.course.id,
                        "title": hit.course.title,
                        "score": hit.score,
                        "matched_terms": hit.matched_terms,
                        "excerpt": hit.excerpt,
                    }
                    for hit in hits
                ],
                indent=2,
            )
        )
        return 0
    if not hits:
        print("没有检索到相关课程。")
        return 0
    print(f"检索到 {len(hits)} 门课程：")
    for index, hit in enumerate(hits, start=1):
        course = hit.course
        print(f"\n{index}. 《{course.title}》（{course.bvid} / P{course.page}）")
        print(f"   命中词：{', '.join(hit.matched_terms) or '—'}")
        print(f"   摘录：{hit.excerpt}")
    return 0


def cmd_status(config: Config, args) -> int:
    db = Database(config.app.db_path)
    db.init()
    if args.task_id:
        task = db.get_task(args.task_id)
        if not task:
            print(f"找不到任务：{args.task_id}", file=sys.stderr)
            return 4
        print(format_task_detail(task))
        return 0
    print(format_task_list(db.list_tasks(limit=args.limit)))
    return 0


def cmd_worker(config: Config, args) -> int:
    db = Database(config.app.db_path)
    db.init()
    services = _build_services(config, db, need_asr=True)
    worker = Worker(config, db, services["ingest"], services["notifier"])
    if args.once:
        worked = worker.run_once()
        print("处理了一个任务。" if worked else "当前没有排队任务。")
        return 0
    print("worker 运行中（Ctrl+C 退出）。")
    try:
        worker.run_forever(poll_interval=args.poll_interval)
    except KeyboardInterrupt:
        worker.stop()
        print("\nworker 已停止。")
    return 0


def cmd_wechat_test(config: Config, args) -> int:
    delivery = WeChatDelivery(config)
    print(delivery.describe())
    if not delivery.configured:
        print("未配置主动投递。请在 DSH-IM 设置页添加投递目标，并设置环境变量。", file=sys.stderr)
        return 2
    result = delivery.send_long(args.text)
    print(result.message)
    return 0 if result.sent else 3


def cmd_export(config: Config, args) -> int:
    db = Database(config.app.db_path)
    db.init()
    course = db.get_course(args.course_id)
    if not course:
        print(f"找不到课程：{args.course_id}", file=sys.stderr)
        return 4
    markdown = [
        f"# {course.title}",
        "",
        f"- BV/分P：{course.bvid}" + (f" / P{course.page}" if course.page > 1 else ""),
        f"- UP 主：{course.uploader}",
        f"- 时长：{format_duration(course.duration_sec)}",
        f"- 来源：{course.source_url}",
        f"- 文本来源：{course.transcript_source}",
        "",
        "## 课程简介",
        "",
        course.summary,
        "",
        "## 知识大纲",
        "",
        course.outline_text() or "（无）",
        "",
        "## 转写全文",
        "",
        course.transcript_text,
        "",
    ]
    output = Path(args.output) if args.output else Path(config.app.data_dir) / "exports" / f"{course.id}.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("\n".join(markdown), encoding="utf-8")
    print(f"已导出：{output}")
    return 0


def cmd_delete(config: Config, args) -> int:
    if not args.yes:
        print("请加 --yes 确认删除。", file=sys.stderr)
        return 2
    db = Database(config.app.db_path)
    db.init()
    if db.delete_course(args.course_id):
        print(f"已删除：{args.course_id}")
        return 0
    print(f"找不到课程：{args.course_id}", file=sys.stderr)
    return 4


def main(argv: Optional[list] = None) -> int:
    ensure_utf8_console()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    try:
        config = _load(args)
    except ConfigError as exc:
        print(f"配置错误：{exc}", file=sys.stderr)
        return 2

    logger = setup_logging(config.app.log_dir, "DEBUG" if args.verbose else config.app.log_level)
    try:
        config.ensure_dirs()
    except OSError as exc:
        print(f"无法创建数据目录：{exc}", file=sys.stderr)
        return 2

    handlers = {
        "env-check": lambda cfg, a: cmd_env_check(cfg),
        "init-db": lambda cfg, a: _init_db(cfg),
        "stats": lambda cfg, a: _stats(cfg),
        "ingest": cmd_ingest,
        "ask": cmd_ask,
        "chat": cmd_chat,
        "list": cmd_list,
        "show": cmd_show,
        "search": cmd_search,
        "status": cmd_status,
        "worker": cmd_worker,
        "wechat-test": cmd_wechat_test,
        "export": cmd_export,
        "delete": cmd_delete,
    }
    handler = handlers.get(args.command)
    if handler is None:  # pragma: no cover
        parser.print_help()
        return 2
    try:
        return int(handler(config, args) or 0)
    except MissingCredentialError as exc:
        print(REDACTOR.redact(str(exc)), file=sys.stderr)
        logger.warning("凭证缺失：%s", exc.names)
        return 2
    except BiliKBError as exc:
        print(REDACTOR.redact(str(exc)), file=sys.stderr)
        logger.warning("命令失败：%s", exc)
        return 3
    except KeyboardInterrupt:
        print("\n已取消。", file=sys.stderr)
        return 130
    except Exception as exc:  # pragma: no cover - 防御
        print(REDACTOR.redact(f"未预期错误：{exc}"), file=sys.stderr)
        logger.exception("未预期错误")
        return 3


def _init_db(config: Config) -> int:
    db = Database(config.app.db_path)
    db.init()
    print(f"数据库已初始化：{config.app.db_path}")
    return 0


def _stats(config: Config) -> int:
    db = Database(config.app.db_path)
    db.init()
    print(json_dumps(db.stats(), indent=2))
    return 0
