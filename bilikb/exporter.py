"""课程 Markdown 导出（CLI 与 UI 共用）。"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from .models import Course
from .utils import format_duration


def course_to_markdown(course: Course) -> str:
    page_label = f" / P{course.page}" if course.page > 1 else ""
    lines = [
        f"# {course.title}",
        "",
        f"- BV/分P：{course.bvid}{page_label}",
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
    return "\n".join(lines)


def export_course(course: Course, output_dir: Path, output_path: Optional[Path] = None) -> Path:
    output = Path(output_path) if output_path else Path(output_dir) / f"{course.id}.md"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(course_to_markdown(course), encoding="utf-8")
    return output
