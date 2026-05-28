from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from invoice_monitor.logging_setup import configure_logging


class TestConfigureLogging:
    def test_default_has_stream_handler(self) -> None:
        root = logging.getLogger()
        original_handlers = list(root.handlers)
        root.handlers.clear()
        try:
            configure_logging("INFO")
            assert any(isinstance(h, logging.StreamHandler) for h in root.handlers)
        finally:
            root.handlers.clear()
            for h in original_handlers:
                root.addHandler(h)

    def test_with_log_file_adds_rotating_handler(self) -> None:
        root = logging.getLogger()
        original_handlers = list(root.handlers)
        root.handlers.clear()
        try:
            with tempfile.NamedTemporaryFile(suffix=".log", delete=False) as f:
                log_path = f.name
            try:
                configure_logging("INFO", log_path)
                handler_types = {type(h).__name__ for h in root.handlers}
                assert "StreamHandler" in handler_types
                assert "RotatingFileHandler" in handler_types

                written = Path(log_path).read_text(encoding="utf-8")
                assert written == ""
            finally:
                Path(log_path).unlink(missing_ok=True)
        finally:
            root.handlers.clear()
            for h in original_handlers:
                root.addHandler(h)

    def test_log_file_creates_parent_directory(self) -> None:
        root = logging.getLogger()
        original_handlers = list(root.handlers)
        root.handlers.clear()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                log_path = Path(tmp) / "nested" / "subdir" / "test.log"
                configure_logging("INFO", str(log_path))
                assert log_path.parent.is_dir()
                handler_types = {type(h).__name__ for h in root.handlers}
                assert "RotatingFileHandler" in handler_types
        finally:
            root.handlers.clear()
            for h in original_handlers:
                root.addHandler(h)
