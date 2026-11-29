from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from bilikb.ui.pages.qa import render_markdown  # noqa: E402
from bilikb.ui.main_window import MainWindow  # noqa: E402
from bilikb.ui_service import UiServices  # noqa: E402
from tests.conftest import make_course  # noqa: E402


@pytest.fixture(scope="module")
def app():
    application = QApplication.instance() or QApplication([])
    yield application


def test_main_window_pages_and_navigation(tmp_config, app):
    services = UiServices(tmp_config)
    services.context.db.upsert_course(make_course())
    window = MainWindow(services)
    window.resize(1100, 720)
    window.show()
    app.processEvents()
    assert window.stack.count() == 6
    for key in ("dashboard", "ingest", "library", "qa", "tasks", "settings"):
        window.switch_page(key)
        app.processEvents()
        assert window.stack.currentWidget() is window.pages[key]
    window.open_course("BV1test00001")
    app.processEvents()
    assert window.library.current_detail is not None
    assert window.library.current_detail.id == "BV1test00001"
    window.tasks.shutdown()
    window.close()


def test_render_markdown_timestamp_and_bold():
    html = render_markdown("**重点**：见 [03:57]。")
    assert "<strong>" in html
    assert 'href="ts:[03:57]"' in html


def test_qa_page_history_and_clear(tmp_config, app):
    services = UiServices(tmp_config)
    services.context.db.upsert_course(make_course())
    services.qa.ask("我学过什么关于线性代数", user_id="ui-test", use_llm=False)
    window = MainWindow(services)
    window.switch_page("qa")
    app.processEvents()
    assert window.qa.history_list.count() >= 1
    window.qa.clear_conversation()
    window.tasks.shutdown()
    window.close()
