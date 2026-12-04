import logging

import pytest

from src.observability.logging_setup import setup_logging


@pytest.fixture(autouse=True)
def _restore_root_logger():
    """Put the root logger back as it was, because logging setup is process-wide."""
    root = logging.getLogger()
    handlers = list(root.handlers)
    level = root.level
    langgraph_level = logging.getLogger("langgraph").level
    yield
    for handler in list(root.handlers):
        if handler not in handlers:
            handler.close()
    root.handlers = handlers
    root.setLevel(level)
    logging.getLogger("langgraph").setLevel(langgraph_level)


def _log_text(log_path):
    """Flush every root handler and return the log file's text."""
    for handler in logging.getLogger().handlers:
        handler.flush()
    return log_path.read_text()


# ---------- setup_logging ----------


def test_setup_logging_writes_log_lines_to_the_log_file(tmp_path):
    log_path = tmp_path / "app.log"
    setup_logging(log_path, "INFO")

    logging.getLogger("src.test").info("case C-1 event 1")

    assert "case C-1 event 1" in _log_text(log_path)


def test_setup_logging_creates_a_missing_log_folder(tmp_path):
    log_path = tmp_path / "runtime" / "app.log"

    setup_logging(log_path, "INFO")

    assert log_path.parent.is_dir()


def test_setup_logging_leaves_out_lines_below_the_level(tmp_path):
    log_path = tmp_path / "app.log"
    setup_logging(log_path, "WARNING")

    logging.getLogger("src.test").info("case C-1 event 1")

    assert "case C-1 event 1" not in _log_text(log_path)


def test_setup_logging_called_twice_writes_each_line_once(tmp_path):
    log_path = tmp_path / "app.log"
    setup_logging(log_path, "INFO")
    setup_logging(log_path, "INFO")

    logging.getLogger("src.test").info("case C-1 event 1")

    assert _log_text(log_path).count("case C-1 event 1") == 1


def test_setup_logging_leaves_out_langgraphs_info_lines(tmp_path):
    log_path = tmp_path / "app.log"
    setup_logging(log_path, "INFO")

    logging.getLogger("langgraph.pregel._retry").info("Retrying task risk_scoring")

    assert "Retrying task" not in _log_text(log_path)


def test_setup_logging_keeps_langgraphs_warnings(tmp_path):
    log_path = tmp_path / "app.log"
    setup_logging(log_path, "INFO")

    logging.getLogger("langgraph").warning("something is wrong")

    assert "something is wrong" in _log_text(log_path)


def test_setup_logging_at_debug_keeps_langgraphs_info_lines(tmp_path):
    log_path = tmp_path / "app.log"
    setup_logging(log_path, "DEBUG")

    logging.getLogger("langgraph.pregel._retry").info("Retrying task risk_scoring")

    assert "Retrying task" in _log_text(log_path)
