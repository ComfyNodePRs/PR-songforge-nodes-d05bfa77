"""Where the extension keeps its OAuth client registration and tokens.

Default: ``<ComfyUI>/user/suno/credentials.json`` (inside ComfyUI's user
directory, which is not shared through the web UI). Override with the
``SUNO_EXT_CONFIG_DIR`` environment variable.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

_LOCK = threading.Lock()
FILE_NAME = "credentials.json"


def config_dir() -> Path:
    override = os.environ.get("SUNO_EXT_CONFIG_DIR")
    if override:
        return Path(override).expanduser()
    try:  # Running inside ComfyUI
        import folder_paths  # type: ignore

        return Path(folder_paths.get_user_directory()) / "suno"
    except Exception:
        return Path.home() / ".comfyui_suno"


def credentials_path() -> Path:
    return config_dir() / FILE_NAME


def load() -> dict[str, Any]:
    path = credentials_path()
    with _LOCK:
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
    return data if isinstance(data, dict) else {}


def save(data: dict[str, Any]) -> None:
    path = credentials_path()
    with _LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".cred-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def update(**fields: Any) -> dict[str, Any]:
    data = load()
    data.update(fields)
    save(data)
    return data


def clear_tokens() -> None:
    data = load()
    data.pop("tokens", None)
    save(data)
