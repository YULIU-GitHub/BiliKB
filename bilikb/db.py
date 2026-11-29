"""SQLite 知识库：课程、FTS5 检索、问答日志与任务队列。"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .errors import DatabaseError
from .models import Course, SearchHit, TaskRecord
from .utils import (
    build_fts_match,
    extract_query_terms,
    json_dumps,
    make_excerpt,
    now_iso,
    to_fts_text,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS courses (
    id TEXT PRIMARY KEY,
    bvid TEXT NOT NULL,
    page INTEGER NOT NULL DEFAULT 1,
    part_title TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    uploader TEXT NOT NULL DEFAULT '',
    duration_sec INTEGER NOT NULL DEFAULT 0,
    source_url TEXT NOT NULL,
    transcript_source TEXT NOT NULL,
    transcript_language TEXT NOT NULL DEFAULT '',
    transcript_text TEXT NOT NULL,
    transcript_segments_json TEXT NOT NULL DEFAULT '[]',
    summary TEXT NOT NULL,
    outline_json TEXT NOT NULL,
    quality_notes TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_courses_bvid ON courses(bvid);
CREATE INDEX IF NOT EXISTS idx_courses_updated ON courses(updated_at DESC);

CREATE VIRTUAL TABLE IF NOT EXISTS courses_fts USING fts5(
    course_id UNINDEXED,
    search_text,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS qa_log (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT '',
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    cited_course_ids TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_qa_log_created ON qa_log(created_at DESC);

CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    source_url TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    stage TEXT NOT NULL DEFAULT 'queued',
    message TEXT NOT NULL DEFAULT '',
    error_code TEXT NOT NULL DEFAULT '',
    course_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, created_at);
"""


class Database:
    def __init__(self, path):
        self.path = Path(path)

    @contextmanager
    def connect(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            connection = sqlite3.connect(str(self.path), timeout=30)
        except (OSError, sqlite3.Error) as exc:
            raise DatabaseError(f"无法打开数据库 {self.path}：{exc}")
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("PRAGMA foreign_keys=ON")
            yield connection
        finally:
            connection.close()

    def init(self) -> None:
        try:
            with self.connect() as connection:
                connection.executescript(SCHEMA)
                connection.commit()
        except sqlite3.Error as exc:
            raise DatabaseError(f"初始化数据库失败：{exc}")

    # ------------------------------------------------------------------ courses
    def upsert_course(self, course: Course) -> Course:
        now = now_iso()
        created = course.created_at or now
        updated = course.updated_at or now
        course.created_at = created
        course.updated_at = updated
        payload = {
            "id": course.id,
            "bvid": course.bvid,
            "page": course.page,
            "part_title": course.part_title,
            "title": course.title,
            "uploader": course.uploader,
            "duration_sec": course.duration_sec,
            "source_url": course.source_url,
            "transcript_source": course.transcript_source,
            "transcript_language": course.transcript_language,
            "transcript_text": course.transcript_text,
            "transcript_segments_json": course.transcript_segments_json,
            "summary": course.summary,
            "outline_json": course.outline_json,
            "quality_notes": course.quality_notes,
            "created_at": created,
            "updated_at": updated,
        }
        search_text = to_fts_text(
            " ".join(
                [
                    course.title,
                    course.part_title,
                    course.uploader,
                    course.summary,
                    course.outline_text(),
                    course.transcript_text,
                ]
            )
        )
        try:
            with self.connect() as connection:
                with connection:
                    connection.execute(
                        """
                        INSERT INTO courses (
                            id, bvid, page, part_title, title, uploader, duration_sec,
                            source_url, transcript_source, transcript_language,
                            transcript_text, transcript_segments_json, summary,
                            outline_json, quality_notes, created_at, updated_at
                        ) VALUES (
                            :id, :bvid, :page, :part_title, :title, :uploader, :duration_sec,
                            :source_url, :transcript_source, :transcript_language,
                            :transcript_text, :transcript_segments_json, :summary,
                            :outline_json, :quality_notes, :created_at, :updated_at
                        )
                        ON CONFLICT(id) DO UPDATE SET
                            bvid=excluded.bvid,
                            page=excluded.page,
                            part_title=excluded.part_title,
                            title=excluded.title,
                            uploader=excluded.uploader,
                            duration_sec=excluded.duration_sec,
                            source_url=excluded.source_url,
                            transcript_source=excluded.transcript_source,
                            transcript_language=excluded.transcript_language,
                            transcript_text=excluded.transcript_text,
                            transcript_segments_json=excluded.transcript_segments_json,
                            summary=excluded.summary,
                            outline_json=excluded.outline_json,
                            quality_notes=excluded.quality_notes,
                            updated_at=excluded.updated_at
                        """,
                        payload,
                    )
                    connection.execute("DELETE FROM courses_fts WHERE course_id = ?", (course.id,))
                    connection.execute(
                        "INSERT INTO courses_fts (course_id, search_text) VALUES (?, ?)",
                        (course.id, search_text),
                    )
        except sqlite3.Error as exc:
            raise DatabaseError(f"写入课程失败：{exc}")
        return course

    def get_course(self, course_id: str) -> Optional[Course]:
        if not course_id:
            return None
        try:
            with self.connect() as connection:
                row = connection.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
        except sqlite3.Error as exc:
            raise DatabaseError(f"读取课程失败：{exc}")
        return course_from_row(row) if row else None

    def list_courses(self, limit: int = 50, offset: int = 0) -> List[Course]:
        try:
            with self.connect() as connection:
                rows = connection.execute(
                    "SELECT * FROM courses ORDER BY updated_at DESC, title ASC LIMIT ? OFFSET ?",
                    (max(1, int(limit)), max(0, int(offset))),
                ).fetchall()
        except sqlite3.Error as exc:
            raise DatabaseError(f"读取课程列表失败：{exc}")
        return [course_from_row(row) for row in rows]

    def count_courses(self, source: str = "") -> int:
        with self.connect() as connection:
            if source and source not in ("all", ""):
                row = connection.execute(
                    "SELECT COUNT(*) AS n FROM courses WHERE transcript_source = ?", (source,)
                ).fetchone()
            else:
                row = connection.execute("SELECT COUNT(*) AS n FROM courses").fetchone()
        return int(row["n"]) if row else 0

    def query_courses(
        self,
        query: str = "",
        source: str = "all",
        sort: str = "created_desc",
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[Course], int]:
        """课程库分页查询：空查询走 SQL，有查询走 FTS + 过滤。"""
        limit = max(1, int(limit))
        offset = max(0, int(offset))
        order_map = {
            "created_desc": "created_at DESC, title ASC",
            "created_asc": "created_at ASC, title ASC",
            "title": "title ASC",
            "duration_desc": "duration_sec DESC",
        }
        order = order_map.get(sort, order_map["created_desc"])
        if not (query or "").strip():
            where = ""
            params: List[Any] = []
            if source and source not in ("all", ""):
                where = "WHERE transcript_source = ?"
                params.append(source)
            try:
                with self.connect() as connection:
                    total_row = connection.execute(
                        f"SELECT COUNT(*) AS n FROM courses {where}", params
                    ).fetchone()
                    rows = connection.execute(
                        f"SELECT * FROM courses {where} ORDER BY {order} LIMIT ? OFFSET ?",
                        params + [limit, offset],
                    ).fetchall()
            except sqlite3.Error as exc:
                raise DatabaseError(f"查询课程失败：{exc}")
            total = int(total_row["n"]) if total_row else 0
            return [course_from_row(row) for row in rows], total

        # FTS 召回后再过滤/分页；个人知识库规模足够。
        hits = self.search_courses(query, top_k=max(limit + offset, 200))
        courses = [hit.course for hit in hits]
        if source and source not in ("all", ""):
            courses = [course for course in courses if course.transcript_source == source]
        if sort == "title":
            courses.sort(key=lambda item: item.title)
        elif sort == "duration_desc":
            courses.sort(key=lambda item: item.duration_sec, reverse=True)
        elif sort == "created_asc":
            courses.sort(key=lambda item: item.created_at)
        else:
            courses.sort(key=lambda item: item.created_at, reverse=True)
        total = len(courses)
        return courses[offset : offset + limit], total

    def delete_course(self, course_id: str) -> bool:
        try:
            with self.connect() as connection:
                with connection:
                    cursor = connection.execute("DELETE FROM courses WHERE id = ?", (course_id,))
                    connection.execute("DELETE FROM courses_fts WHERE course_id = ?", (course_id,))
                    return cursor.rowcount > 0
        except sqlite3.Error as exc:
            raise DatabaseError(f"删除课程失败：{exc}")

    def rebuild_fts(self) -> int:
        courses = self.list_courses(limit=1000000)
        with self.connect() as connection:
            with connection:
                connection.execute("DELETE FROM courses_fts")
                for course in courses:
                    search_text = to_fts_text(
                        " ".join(
                            [
                                course.title,
                                course.part_title,
                                course.uploader,
                                course.summary,
                                course.outline_text(),
                                course.transcript_text,
                            ]
                        )
                    )
                    connection.execute(
                        "INSERT INTO courses_fts (course_id, search_text) VALUES (?, ?)",
                        (course.id, search_text),
                    )
        return len(courses)

    # ------------------------------------------------------------------- search
    def search_courses(self, query: str, top_k: int = 5) -> List[SearchHit]:
        query = (query or "").strip()
        if not query:
            return []
        top_k = max(1, int(top_k))
        terms = extract_query_terms(query)
        if not terms:
            terms = [query]
        hits: Dict[str, SearchHit] = {}

        match_expression = build_fts_match(terms)
        if match_expression:
            try:
                with self.connect() as connection:
                    rows = connection.execute(
                        """
                        SELECT course_id, bm25(courses_fts) AS rank
                        FROM courses_fts
                        WHERE courses_fts MATCH ?
                        ORDER BY rank
                        LIMIT ?
                        """,
                        (match_expression, max(top_k * 4, top_k)),
                    ).fetchall()
                    for row in rows:
                        course = connection.execute(
                            "SELECT * FROM courses WHERE id = ?", (row["course_id"],)
                        ).fetchone()
                        if not course:
                            continue
                        model = course_from_row(course)
                        hits[model.id] = SearchHit(
                            course=model,
                            score=float(row["rank"]),
                            matched_terms=_matched_terms(model, terms),
                            excerpt=_excerpt_for(model, terms),
                        )
            except sqlite3.Error:
                # FTS 语法异常时走 LIKE 兜底，不让问答整体失败。
                hits = {}

        if len(hits) < top_k:
            for hit in self._like_search(query, terms, top_k):
                hits.setdefault(hit.course.id, hit)

        ordered = sorted(
            hits.values(),
            key=lambda hit: (-len(hit.matched_terms), hit.score, hit.course.updated_at),
        )
        return ordered[:top_k]

    def _like_search(self, query: str, terms: Sequence[str], top_k: int) -> List[SearchHit]:
        patterns: List[str] = []
        for term in list(terms) + [query]:
            term = (term or "").strip()
            if len(term) >= 2:
                patterns.append(term)
        if not patterns:
            return []
        hits: Dict[str, SearchHit] = {}
        try:
            with self.connect() as connection:
                for pattern in patterns:
                    like = f"%{pattern}%"
                    rows = connection.execute(
                        """
                        SELECT * FROM courses
                        WHERE title LIKE ? OR part_title LIKE ? OR summary LIKE ?
                           OR outline_json LIKE ? OR transcript_text LIKE ?
                        ORDER BY updated_at DESC
                        LIMIT ?
                        """,
                        (like, like, like, like, like, max(top_k * 3, top_k)),
                    ).fetchall()
                    for row in rows:
                        model = course_from_row(row)
                        matched = _matched_terms(model, terms)
                        existing = hits.get(model.id)
                        if existing:
                            existing.matched_terms = sorted(set(existing.matched_terms) | set(matched))
                        else:
                            hits[model.id] = SearchHit(
                                course=model,
                                score=0.0,
                                matched_terms=matched,
                                excerpt=_excerpt_for(model, terms),
                            )
        except sqlite3.Error as exc:
            raise DatabaseError(f"检索课程失败：{exc}")
        return list(hits.values())

    # ------------------------------------------------------------------ qa log
    def log_qa(self, user_id: str, question: str, answer: str, cited_course_ids: Iterable[str]) -> str:
        qa_id = uuid.uuid4().hex
        try:
            with self.connect() as connection:
                with connection:
                    connection.execute(
                        """
                        INSERT INTO qa_log (id, user_id, question, answer, cited_course_ids, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            qa_id,
                            user_id or "",
                            question,
                            answer,
                            json_dumps(list(cited_course_ids)),
                            now_iso(),
                        ),
                    )
        except sqlite3.Error as exc:
            raise DatabaseError(f"写入问答日志失败：{exc}")
        return qa_id

    def recent_qa(self, limit: int = 20) -> List[Dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM qa_log ORDER BY created_at DESC LIMIT ?", (max(1, int(limit)),)
            ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------- tasks
    def create_task(self, kind: str, source_url: str, course_id: str = "") -> TaskRecord:
        task_id = uuid.uuid4().hex
        now = now_iso()
        try:
            with self.connect() as connection:
                with connection:
                    connection.execute(
                        """
                        INSERT INTO tasks (id, kind, source_url, status, stage, message, error_code, course_id, created_at, updated_at)
                        VALUES (?, ?, ?, 'queued', 'queued', '', '', ?, ?, ?)
                        """,
                        (task_id, kind, source_url, course_id, now, now),
                    )
        except sqlite3.Error as exc:
            raise DatabaseError(f"创建任务失败：{exc}")
        task = self.get_task(task_id)
        if task is None:  # pragma: no cover - defensive
            raise DatabaseError("创建任务后无法读取任务")
        return task

    def update_task(
        self,
        task_id: str,
        *,
        status: Optional[str] = None,
        stage: Optional[str] = None,
        message: Optional[str] = None,
        error_code: Optional[str] = None,
        course_id: Optional[str] = None,
    ) -> None:
        fields: List[str] = []
        values: List[Any] = []
        for column, value in (
            ("status", status),
            ("stage", stage),
            ("message", message),
            ("error_code", error_code),
            ("course_id", course_id),
        ):
            if value is not None:
                fields.append(f"{column} = ?")
                values.append(value)
        fields.append("updated_at = ?")
        values.append(now_iso())
        values.append(task_id)
        try:
            with self.connect() as connection:
                with connection:
                    connection.execute(f"UPDATE tasks SET {', '.join(fields)} WHERE id = ?", values)
        except sqlite3.Error as exc:
            raise DatabaseError(f"更新任务失败：{exc}")

    def get_task(self, task_id: str) -> Optional[TaskRecord]:
        with self.connect() as connection:
            row = connection.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return task_from_row(row) if row else None

    def list_tasks(
        self, status: Optional[str] = None, limit: int = 50, offset: int = 0
    ) -> List[TaskRecord]:
        limit = max(1, int(limit))
        offset = max(0, int(offset))
        with self.connect() as connection:
            if status and status not in ("all", ""):
                rows = connection.execute(
                    "SELECT * FROM tasks WHERE status = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
                    (status, limit, offset),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ? OFFSET ?",
                    (limit, offset),
                ).fetchall()
        return [task_from_row(row) for row in rows]

    def count_tasks(self, status: Optional[str] = None) -> int:
        with self.connect() as connection:
            if status and status not in ("all", ""):
                row = connection.execute(
                    "SELECT COUNT(*) AS n FROM tasks WHERE status = ?", (status,)
                ).fetchone()
            else:
                row = connection.execute("SELECT COUNT(*) AS n FROM tasks").fetchone()
        return int(row["n"]) if row else 0

    def claim_next_task(self) -> Optional[TaskRecord]:
        try:
            with self.connect() as connection:
                connection.execute("BEGIN IMMEDIATE")
                row = connection.execute(
                    "SELECT * FROM tasks WHERE status = 'queued' ORDER BY created_at ASC LIMIT 1"
                ).fetchone()
                if not row:
                    connection.commit()
                    return None
                connection.execute(
                    "UPDATE tasks SET status = 'running', stage = 'starting', updated_at = ? WHERE id = ?",
                    (now_iso(), row["id"]),
                )
                connection.commit()
        except sqlite3.Error as exc:
            raise DatabaseError(f"领取任务失败：{exc}")
        return self.get_task(row["id"])

    def task_counts(self) -> Dict[str, int]:
        with self.connect() as connection:
            rows = connection.execute("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status").fetchall()
        return {str(row["status"]): int(row["n"]) for row in rows}

    # ------------------------------------------------------------------- stats
    def stats(self) -> Dict[str, Any]:
        with self.connect() as connection:
            courses = connection.execute("SELECT COUNT(*) AS n FROM courses").fetchone()
            chars = connection.execute("SELECT COALESCE(SUM(LENGTH(transcript_text)), 0) AS n FROM courses").fetchone()
            qa = connection.execute("SELECT COUNT(*) AS n FROM qa_log").fetchone()
            latest = connection.execute("SELECT MAX(updated_at) AS t FROM courses").fetchone()
        size = self.path.stat().st_size if self.path.exists() else 0
        return {
            "db_path": str(self.path),
            "db_size_bytes": size,
            "courses": int(courses["n"]) if courses else 0,
            "transcript_chars": int(chars["n"]) if chars else 0,
            "qa_count": int(qa["n"]) if qa else 0,
            "latest_update": (latest["t"] if latest else None),
            "tasks": self.task_counts(),
        }


def course_from_row(row: sqlite3.Row) -> Course:
    data = dict(row)
    return Course(
        id=data.get("id", ""),
        bvid=data.get("bvid", ""),
        page=int(data.get("page", 1) or 1),
        part_title=data.get("part_title", "") or "",
        title=data.get("title", "") or "",
        uploader=data.get("uploader", "") or "",
        duration_sec=int(data.get("duration_sec", 0) or 0),
        source_url=data.get("source_url", "") or "",
        transcript_source=data.get("transcript_source", "") or "",
        transcript_language=data.get("transcript_language", "") or "",
        transcript_text=data.get("transcript_text", "") or "",
        transcript_segments_json=data.get("transcript_segments_json", "[]") or "[]",
        summary=data.get("summary", "") or "",
        outline_json=data.get("outline_json", "[]") or "[]",
        quality_notes=data.get("quality_notes", "[]") or "[]",
        created_at=data.get("created_at", "") or "",
        updated_at=data.get("updated_at", "") or "",
    )


def task_from_row(row: sqlite3.Row) -> TaskRecord:
    data = dict(row)
    return TaskRecord(
        id=data.get("id", ""),
        kind=data.get("kind", ""),
        source_url=data.get("source_url", ""),
        status=data.get("status", ""),
        stage=data.get("stage", ""),
        message=data.get("message", "") or "",
        error_code=data.get("error_code", "") or "",
        course_id=data.get("course_id", "") or "",
        created_at=data.get("created_at", "") or "",
        updated_at=data.get("updated_at", "") or "",
    )


def _haystack(course: Course) -> str:
    return "\n".join(
        [course.title, course.part_title, course.uploader, course.summary, course.outline_text(), course.transcript_text]
    ).lower()


def _matched_terms(course: Course, terms: Sequence[str]) -> List[str]:
    haystack = _haystack(course)
    return [term for term in terms if term and str(term).lower() in haystack]


def _excerpt_for(course: Course, terms: Sequence[str]) -> str:
    sources = [course.summary, course.outline_text(), course.transcript_text, course.title]
    for source in sources:
        excerpt = make_excerpt(source, terms)
        if excerpt and any(str(term).lower() in excerpt.lower() for term in terms if term):
            return excerpt
    return make_excerpt(course.summary or course.transcript_text, terms)
