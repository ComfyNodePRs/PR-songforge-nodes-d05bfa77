"""Mozart Upload: send ComfyUI audio (or an audio file) to Mozart, for Cover, Edit Section and MIDI.

Uploading is free, but counts toward Mozart's daily limits (300 files, 5 GiB a
day on API plans). The idempotency key is built from the file's own bytes and
the purpose, so running the node again with the same audio replays the first
upload for 24 hours instead of sending the file again.

The node outputs ``upload:<id>``. Connect it to ``song_id`` of Mozart Cover,
Mozart Edit Section or Mozart MIDI; they then send the upload instead of a
library song.
"""

from __future__ import annotations

import hashlib
import io
import json
import wave
from pathlib import Path
from typing import Any

import requests

from .mozart import CATEGORY, HAS_KEY, UPLOAD_PREFIX, WAIT_INPUT, _clean, client, wait_upload
from .mozart_client import MozartError, idempotency_key

MAX_UPLOAD_BYTES = 500 * 1024 * 1024
AUDIO_TYPES = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".flac": "audio/flac", ".m4a": "audio/mp4",
               ".ogg": "audio/ogg", ".aac": "audio/aac"}


def audio_to_wav(audio: dict[str, Any]) -> bytes:
    """ComfyUI AUDIO ({'waveform': [B, C, N] float, 'sample_rate'}) -> 16-bit PCM WAV bytes (first item)."""
    import numpy as np

    wave_data = audio["waveform"]
    if hasattr(wave_data, "detach"):
        wave_data = wave_data.detach().cpu().float().numpy()
    arr = np.asarray(wave_data, dtype=np.float32)
    if arr.ndim == 3:
        arr = arr[0]
    if arr.ndim == 1:
        arr = arr[None, :]
    channels = min(arr.shape[0], 2)
    pcm = (np.clip(arr[:channels], -1.0, 1.0) * 32767.0).astype("<i2").T  # [N, C]
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(int(audio["sample_rate"]))
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def _resolve_path(file_path: str) -> Path:
    p = Path(file_path.strip().strip('"'))
    if not p.is_absolute():
        try:
            import folder_paths  # type: ignore
            for base in (folder_paths.get_input_directory(), folder_paths.get_output_directory()):
                if (Path(base) / p).is_file():
                    return Path(base) / p
        except Exception:
            pass
    return p


def send_file(up: dict[str, Any], data: bytes, http=None) -> None:
    """Send the bytes to Mozart's one-time upload link, exactly as Mozart asks (method + headers).
    The link is presigned: no Mozart API key goes with it."""
    url = str(up.get("upload_url") or "")
    if not url.startswith("https://"):
        raise MozartError(f"Mozart gave no usable upload link: {json.dumps(up)[:300]}")
    method = str(up.get("upload_method") or "PUT").upper()
    headers = {str(k): str(v) for k, v in (up.get("upload_headers") or {}).items()}
    http = http or requests
    try:
        res = http.request(method, url, data=data, headers=headers, timeout=(10, 600))
    except requests.RequestException as exc:
        raise MozartError(f"Sending the file to Mozart failed ({type(exc).__name__}).") from None
    if res.status_code not in (200, 201, 204):
        raise MozartError(f"Sending the file to Mozart failed (HTTP {res.status_code}): "
                          f"{(getattr(res, 'text', '') or '')[:200]}")


class MozartUpload:
    """Send audio to Mozart so Cover, Edit Section or MIDI can use it. Free (300 files a day)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "purpose": (["cover", "midi"], {"default": "cover",
                            "tooltip": "What the file is for. 'cover' is for Mozart Cover and Edit Section; "
                                       "'midi' is for Mozart MIDI."}),
                "max_wait_seconds": WAIT_INPUT,
            },
            "optional": {
                "audio": ("AUDIO", {"tooltip": "Any ComfyUI audio, e.g. from Suno Load Audio or Load Audio. "
                                               "Sent as WAV."}),
                "file_path": ("STRING", {"default": "",
                              "tooltip": "Or a file: a full path, or a name in ComfyUI's input/output folder. "
                                         "Used when no audio is connected."}),
                "title": ("STRING", {"default": "", "tooltip": "File name to show in Mozart."}),
                "has_key": HAS_KEY,
            },
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("source_id", "upload_json")
    FUNCTION = "run"
    CATEGORY = f"{CATEGORY}/edit"
    OUTPUT_NODE = True
    DESCRIPTION = ("Sends audio to Mozart (free). Connect source_id to song_id of Mozart Cover, "
                   "Edit Section or MIDI. The same audio again reuses the first upload.")

    def run(self, purpose: str, max_wait_seconds: int, audio: dict[str, Any] | None = None,
            file_path: str = "", title: str = "", has_key: bool | None = None):
        if audio is not None:
            data = audio_to_wav(audio)
            name, ctype = (_clean(title) or "comfyui-audio") + ".wav", "audio/wav"
        elif _clean(file_path):
            path = _resolve_path(file_path)
            if not path.is_file():
                raise MozartError(f"File not found: {path}")
            ctype = AUDIO_TYPES.get(path.suffix.lower())
            if not ctype:
                raise MozartError(f"{path.suffix or 'This file'} isn't an audio type Mozart takes "
                                  f"({', '.join(sorted(AUDIO_TYPES))}).")
            data = path.read_bytes()
            name = (_clean(title) + path.suffix.lower()) if _clean(title) else path.name
        else:
            raise MozartError("Connect audio, or give a file_path.")
        if len(data) > MAX_UPLOAD_BYTES:
            raise MozartError(f"The file is {len(data) / 2**20:.0f} MiB; Mozart takes at most 500 MiB.")
        body = {"purpose": purpose, "filename": name[:255], "content_type": ctype, "size_bytes": len(data)}
        digest = hashlib.sha256(data).hexdigest()
        c = client()
        print(f"[Mozart] Upload: {name}, {len(data) / 2**20:.1f} MiB, for {purpose}")
        up = c.post("uploads", body, idem=idempotency_key("uploads", {**body, "sha256": digest}, 1))
        upload_id = str(up.get("id") or "")
        if not upload_id:
            raise MozartError(f"Mozart made no upload: {json.dumps(up)[:300]}")
        if up.get("status") == "awaiting_file":
            if not up.get("upload_url"):  # a replayed reply can omit the link; ask again (free)
                up = c.get(f"uploads/{upload_id}")
            if up.get("status") == "awaiting_file":
                send_file(up, data)
        ready = wait_upload(c, upload_id, max_wait_seconds, just_sent=True)
        dur = ready.get("duration_seconds")
        text = f"Uploaded {name} as {upload_id}" + (f" ({float(dur):.0f} s)" if isinstance(dur, (int, float)) else "")
        print(f"[Mozart] {text}")
        return {"ui": {"text": [text]},
                "result": (UPLOAD_PREFIX + upload_id, json.dumps(ready, indent=2, ensure_ascii=False))}


NODE_CLASS_MAPPINGS = {"MozartUpload": MozartUpload}
NODE_DISPLAY_NAME_MAPPINGS = {"MozartUpload": "Mozart Upload"}
