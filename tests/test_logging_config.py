"""Tests for csage.logging_config."""

from __future__ import annotations

import logging
from pathlib import Path

from csage.logging_config import setup_logging


def test_setup_does_not_create_dir(tmp_path: Path):
    """Calling setup_logging must not materialize the log directory.

    The log dir lives under the csage backup root; pre-creating it laid down
    cache/log artifacts that later tripped the legacy → XDG migration
    collision check (see paths.migrate_legacy_backup_dir).
    """
    log_dir = tmp_path / "should-not-exist"
    logger = setup_logging(log_dir)
    try:
        assert not log_dir.exists()
        # File handler is registered but stays unopened until first emit.
        assert logger.handlers
    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)


def test_dir_is_created_on_first_log(tmp_path: Path):
    log_dir = tmp_path / "lazy"
    logger = setup_logging(log_dir)
    try:
        assert not log_dir.exists()
        logger.warning("trigger")
        for handler in logger.handlers:
            handler.flush()
        assert log_dir.is_dir()
        assert (log_dir / "csage.log").exists()
    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)


def test_log_file_is_utf8_whatever_the_locale(tmp_path: Path):
    """On Windows the locale's code page cannot hold every account name."""
    logger = setup_logging(tmp_path)
    try:
        assert logger.handlers[0].encoding == "utf-8"
        logger.info("Zo\u00eb \u2192 org")
        logger.handlers[0].flush()
        text = (tmp_path / "csage.log").read_bytes().decode("utf-8")
        assert "Zo\u00eb \u2192 org" in text
    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)


def test_debug_adds_console_handler(tmp_path: Path):
    log_dir = tmp_path / "dbg"
    logger = setup_logging(log_dir, debug=True)
    try:
        assert logger.level == logging.DEBUG
        assert any(
            isinstance(h, logging.StreamHandler)
            and not isinstance(h, logging.FileHandler)
            for h in logger.handlers
        )
    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)
