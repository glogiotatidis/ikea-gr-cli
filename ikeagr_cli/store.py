"""Config and session storage under ``~/.config/ikeagr-cli``.

Files are written atomically with mode 0600. No password is ever stored here.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Optional

CONFIG_DIR_ENV = "IKEAGR_CONFIG_DIR"
COOKIE_FILE = "cookies.json"
CONFIG_FILE = "config.json"


class StoreError(RuntimeError):
    pass


def config_dir() -> Path:
    override = os.environ.get(CONFIG_DIR_ENV)
    if override:
        return Path(override).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "ikeagr-cli"


def cookie_path() -> Path:
    return config_dir() / COOKIE_FILE


def config_path() -> Path:
    return config_dir() / CONFIG_FILE


def _read_json(path: Path, default: Any) -> Any:
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data: Any) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
        descriptor, temporary = tempfile.mkstemp(
            dir=str(path.parent), prefix=path.name + ".", suffix=".tmp"
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary, 0o600)
            os.replace(temporary, path)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise StoreError(f"cannot write {path}: {exc}") from exc


def load_cookies() -> list[dict[str, Any]]:
    data = _read_json(cookie_path(), [])
    return data if isinstance(data, list) else []


def save_cookies(cookies: list[dict[str, Any]]) -> None:
    _write_json(cookie_path(), cookies)


def load_config() -> dict[str, Any]:
    data = _read_json(config_path(), {})
    return data if isinstance(data, dict) else {}


def save_config(config: dict[str, Any]) -> None:
    _write_json(config_path(), config)
