"""Rotating file logger and global exception hooks for ThockFlow (never logs keystroke content)."""

import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler


def get_log_dir() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    log_dir = os.path.join(appdata, "ThockFlow", "logs")
    os.makedirs(log_dir, exist_ok=True)
    return log_dir


def setup_logging() -> logging.Logger:
    logger = logging.getLogger("thockflow")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)

    log_path = os.path.join(get_log_dir(), "thockflow.log")
    handler = RotatingFileHandler(log_path, maxBytes=1_048_576, backupCount=3, encoding="utf-8")
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(threadName)s: %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)

    def _sys_excepthook(exc_type, exc_val, exc_tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_val, exc_tb)
            return
        logger.critical("Unhandled exception", exc_info=(exc_type, exc_val, exc_tb))

    def _thread_excepthook(args):
        logger.critical(
            "Unhandled thread exception in %s",
            getattr(args.thread, "name", "unknown"),
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = _sys_excepthook
    threading.excepthook = _thread_excepthook
    return logger
