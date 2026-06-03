import json
import logging

import structlog

from mcpo.observability.logging import configure_logging


def reset_logging_state():
    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    structlog.reset_defaults()


def test_configure_logging_flag_off_preserves_stdlib_logging(monkeypatch):
    reset_logging_state()
    monkeypatch.delenv("MCPO_STRUCTLOG_ENABLED", raising=False)

    configure_logging(logging.INFO)
    logging.getLogger("test").info("hi")

    assert logging.getLogger().level == logging.INFO


def test_configure_logging_flag_on_emits_json(monkeypatch, capsys):
    reset_logging_state()
    monkeypatch.setenv("MCPO_STRUCTLOG_ENABLED", "true")
    monkeypatch.setenv("MCPO_LOG_FORMAT", "json")

    configure_logging(logging.INFO)
    structlog.get_logger("test").info("event")

    captured = capsys.readouterr()
    record = json.loads(captured.err)

    assert record["event"] == "event"
    assert record["level"] == "info"
    assert "timestamp" in record
