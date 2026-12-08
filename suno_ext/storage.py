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

_LOCK = threading.RLock()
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


def credentials_path(file: str = FILE_NAME) -> Path:
    return config_dir() / file


def load(file: str = FILE_NAME) -> dict[str, Any]:
    path = credentials_path(file)
    with _LOCK:
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # Keep the unreadable file for the user instead of overwriting it on the next save.
            bad = path.with_suffix(".unreadable.json")
            try:
                if not bad.exists():
                    path.replace(bad)
                print(f"[Suno] {path.name} could not be read; moved it to {bad.name}. Sign in again.")
            except OSError:
                pass
            return {}
    return data if isinstance(data, dict) else {}


def save(data: dict[str, Any], file: str = FILE_NAME) -> None:
    path = credentials_path(file)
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


def update(_file: str = FILE_NAME, **fields: Any) -> dict[str, Any]:
    with _LOCK:  # one lock across read, change and write, so two writers can't drop a field
        data = load(_file)
        data.update(fields)
        save(data, _file)
    return data


def remove(*keys: str, file: str = FILE_NAME) -> None:
    with _LOCK:
        data = load(file)
        for k in keys:
            data.pop(k, None)
        save(data, file)


def clear_tokens(file: str = FILE_NAME) -> None:
    remove("tokens", file=file)
