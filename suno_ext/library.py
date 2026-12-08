"""Library, upload and song-info nodes: work with songs you already have, for free.

* Suno Library lists or searches your suno.com songs (library-list / library-search /
  library-liked) and outputs clip ids for Load Audio, Extend, Cover and Stems.
* Suno Upload Audio sends a ComfyUI AUDIO (or an audio file) to your Suno library
  (audio-upload-create, HTTP PUT, audio-upload-complete). Uploads spend no credits.
  The same audio is uploaded only once: its hash is remembered in user/suno/uploads.json.
* Suno Song Info reads one song's title, lyrics, style, duration, links and cover image.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import threading
import time
import wave
from pathlib import Path
from typing import Any

import requests

from . import storage
from .generate import CATEGORY, SunoError, fetch_bytes, pick_id, split_ids, wait_for_clips
from . import generate as _g
from .mcp_client import MCPError

LIB_CATEGORY = f"{CATEGORY}/library"
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
UPLOAD_CACHE = "uploads.json"
_cache_lock = threading.Lock()

SOURCES = ["my songs", "search", "liked by me (anyone's)"]
ORIGINS = ["any", "upload", "cover", "extension", "remaster"]
VISIBILITY = ["any", "public", "private"]


def _first(d: Any, *keys: str) -> Any:
    if isinstance(d, dict):
        for k in keys:
            if d.get(k) not in (None, "", [], {}):
                return d[k]
    return None


def clip_field(clip: dict[str, Any], *keys: str) -> Any:
    """A field from the clip itself or its `metadata`."""
    hit = _first(clip, *keys)
    return hit if hit is not None else _first(clip.get("metadata") or {}, *keys)


def library_items(result: dict[str, Any]) -> list[dict[str, Any]]:
    """The songs in a library page, whatever the list is called."""
    for key in ("items", "clips", "songs", "data", "results"):
        items = result.get(key)
        if isinstance(items, list):
            return [i for i in items if isinstance(i, dict) and i.get("id")]
    for value in result.values():
        if isinstance(value, list) and value and all(isinstance(i, dict) and i.get("id") for i in value):
            return value
    return []


def is_stem_clip(clip: dict[str, Any]) -> bool:
    """True for a stem made by Suno's stem split, such as 'My Song - Vocals'."""
    from .remix import _PART_ALIASES, STEM_PARTS
    for key in ("stem_type", "stem_from_id", "stem_of"):
        if clip.get(key):
            return True
    title = str(clip.get("title") or "")
    if " - " not in title:
        return False
    tail = title.rsplit(" - ", 1)[1].strip().lower()
    return tail in STEM_PARTS or tail in _PART_ALIASES


def song_line(n: int, clip: dict[str, Any]) -> str:
    dur = clip_field(clip, "duration")
    style = clip_field(clip, "tags", "style")
    parts = [f"{n}. {clip.get('title') or '(untitled)'}"]
    if dur:
        try:
            parts.append(f"{round(float(dur))} s")
        except (TypeError, ValueError):
            pass
    if style:
        parts.append(str(style)[:60])
    parts.append(str(clip.get("id")))
    return " | ".join(parts)


class SunoLibrary:
    """List or search your suno.com songs and pass their ids on. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "source": (SOURCES, {"default": "my songs",
                           "tooltip": "my songs = newest first. search = title or style contains 'query'. "
                                      "liked = songs you liked on suno.com, by anyone."}),
                "query": ("STRING", {"default": "", "tooltip": "Text in the title or style (search only)."}),
                "limit": ("INT", {"default": 10, "min": 1, "max": 50}),
                "pick": ("INT", {"default": 1, "min": 1, "max": 50,
                                 "tooltip": "Which song in the list goes to clip_id (1 = newest / first)."}),
            },
            "optional": {
                "origin": (ORIGINS, {"default": "any"}),
                "visibility": (VISIBILITY, {"default": "any"}),
                "only_liked": ("BOOLEAN", {"default": False}),
                "workspace_id": ("STRING", {"default": ""}),
                "refresh": ("INT", {"default": 0, "min": 0, "max": 2**31 - 1,
                                    "tooltip": "Change to read the library again."}),
                "skip_stems": ("BOOLEAN", {"default": True,
                               "tooltip": "Leave out stems such as 'Song - Vocals' or 'Song - Instrumental', so "
                                          "'pick' lands on whole songs. Off = list stems too."}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("clip_id", "clip_ids", "list", "raw_json")
    FUNCTION = "run"
    CATEGORY = LIB_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Lists or searches the songs in your suno.com library, so you can extend, cover, split or "
                   "load a song you already have instead of generating a new one. Spends no credits.")

    def run(self, source: str, query: str, limit: int, pick: int, origin: str = "any",
            visibility: str = "any", only_liked: bool = False, workspace_id: str = "", refresh: int = 0,
            skip_stems: bool = True):
        # Ask for more when stems are skipped, so 'limit' whole songs are still shown.
        args: dict[str, Any] = {"limit": min(50, int(limit) * 3) if skip_stems else int(limit)}
        if source.startswith("liked"):
            tool = "library-liked"
        else:
            tool = "library-search" if source == "search" else "library-list"
            if tool == "library-search":
                if not query.strip():
                    raise SunoError("Write something to search for in 'query'.")
                args["query"] = query.strip()[:200]
            if origin != "any":
                args["origin"] = origin
            if visibility != "any":
                args["visibility"] = visibility
            if only_liked:
                args["liked"] = True
            if workspace_id.strip():
                args["workspace_id"] = workspace_id.strip()
        try:
            result = _g.shared_client().call_tool(tool, args)
        except MCPError as exc:
            raise SunoError(str(exc)) from None
        items = library_items(result)
        if not items:
            raise SunoError("No songs found." + (f" (search: '{query.strip()}')" if tool == "library-search" else ""))
        note = ""
        if skip_stems:
            songs = [c for c in items if not is_stem_clip(c)]
            skipped = len(items) - len(songs)
            if songs:
                items = songs
                if skipped:
                    note = f"\n({skipped} stem(s) left out; turn off skip_stems to list them.)"
            else:
                note = "\n(Only stems found, so they are listed.)"
        items = items[: int(limit)]
        chosen = items[min(pick, len(items)) - 1]
        text = "\n".join(song_line(n, c) for n, c in enumerate(items, 1)) + note
        text += f"\n\nPicked {min(pick, len(items))}: {chosen.get('title') or chosen['id']}"
        ids = [str(c["id"]) for c in items]
        return {"ui": {"text": [text]},
                "result": (str(chosen["id"]), ",".join(ids), text,
                           json.dumps(result, indent=2, ensure_ascii=False))}


# ------------------------------------------------------------------ upload

def encode_audio(audio: dict[str, Any], fmt: str = "mp3") -> tuple[bytes, str]:
    """ComfyUI AUDIO -> (file bytes, extension). mp3 through PyAV when it can encode it, else wav."""
    import numpy as np

    wave_t = audio["waveform"]
    arr = wave_t.detach().cpu().numpy() if hasattr(wave_t, "detach") else np.asarray(wave_t)
    if arr.ndim == 3:
        arr = arr[0]
    if arr.ndim == 1:
        arr = arr[None, :]
    arr = np.clip(arr.astype(np.float32), -1.0, 1.0)
    rate = int(audio["sample_rate"])
    channels = min(arr.shape[0], 2)
    arr = arr[:channels]
    if fmt == "mp3":
        try:
            return _encode_mp3(arr, rate), "mp3"
        except Exception as exc:  # no mp3 encoder in this PyAV build
            print(f"[Suno] Upload: mp3 encoding unavailable ({type(exc).__name__}); sending wav")
    pcm = (arr.T * 32767.0).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue(), "wav"


def _encode_mp3(arr, rate: int) -> bytes:
    import av
    import numpy as np

    buf = io.BytesIO()
    layout = "stereo" if arr.shape[0] == 2 else "mono"
    with av.open(buf, "w", format="mp3") as out:
        stream = out.add_stream("mp3", rate=rate)
        stream.layout = layout
        stream.bit_rate = 320_000
        frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(arr), format="fltp", layout=layout)
        frame.sample_rate = rate
        for packet in stream.encode(frame):
            out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)
    data = buf.getvalue()
    if len(data) < 64:
        raise ValueError("empty mp3")
    return data


def _cache_path() -> Path:
    return storage.config_dir() / UPLOAD_CACHE


def cached_upload(digest: str) -> str | None:
    with _cache_lock:
        try:
            data = json.loads(_cache_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
    entry = data.get(digest) if isinstance(data, dict) else None
    return entry.get("clip_id") if isinstance(entry, dict) else None


def remember_upload(digest: str, clip_id: str, title: str) -> None:
    path = _cache_path()
    with _cache_lock:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}
        data[digest] = {"clip_id": clip_id, "title": title, "uploaded_at": int(time.time())}
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)


def session_id(created: dict[str, Any]) -> str:
    return str(_first(created, "upload_session_id", "session_id", "upload_id", "id") or "")


def put_file(url: str, data: bytes, content_type: str, headers: dict[str, str] | None = None, http=None) -> None:
    if not url.startswith("https://"):
        raise SunoError("Suno gave a non-HTTPS upload address; not sending the file.")
    h = {"Content-Type": content_type}
    h.update({str(k): str(v) for k, v in (headers or {}).items()})
    try:
        res = (http or requests).put(url, data=data, headers=h, timeout=(10, 300))
    except requests.RequestException as exc:
        raise SunoError(f"Upload to Suno's storage failed ({type(exc).__name__}). Run the node again.") from None
    if not 200 <= res.status_code < 300:
        raise SunoError(f"Suno's storage refused the file (HTTP {res.status_code}).")


CONTENT_TYPES = {"mp3": "audio/mpeg", "wav": "audio/wav", "flac": "audio/flac", "m4a": "audio/mp4",
                 "ogg": "audio/ogg", "aac": "audio/aac"}


def upload_bytes(data: bytes, ext: str, title: str, client=None, http=None,
                 wait_s: int = 600) -> tuple[str, dict[str, Any]]:
    """Upload once per distinct file; return (clip id, final clip)."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise SunoError(f"The file is {len(data) // (1024 * 1024)} MB; the upload limit here is 100 MB.")
    client = client or _g.shared_client()
    digest = hashlib.sha256(data).hexdigest()
    known = cached_upload(digest)
    if known:
        print(f"[Suno] Upload: this audio was uploaded before as {known}; reusing it")
        clips = wait_for_clips([known], "complete", wait_s, client)
        return known, clips[0]
    args: dict[str, Any] = {}
    if title:
        args["title"] = title[:256]
    try:
        created = client.call_tool("audio-upload-create", args)
    except MCPError as exc:
        raise SunoError(str(exc)) from None
    url = _first(created, "upload_url", "url")
    sid = session_id(created)
    if not url or not sid:
        raise SunoError(f"Suno's upload reply had no upload address: {json.dumps(created)[:300]}")
    print(f"[Suno] Upload: sending {len(data) // 1024} KB")
    put_file(str(url), data, CONTENT_TYPES.get(ext, "application/octet-stream"),
             created.get("upload_headers") if isinstance(created.get("upload_headers"), dict) else None, http)
    done: dict[str, Any] = {}
    for attempt in range(5):  # 409 while the file is still landing in storage
        try:
            done = client.call_tool("audio-upload-complete", {"id": sid, **({"title": title[:256]} if title else {})})
            break
        except MCPError as exc:
            still_landing = "409" in str(exc) or "conflict" in str(exc).lower()
            if not still_landing or attempt == 4:
                raise SunoError(f"{exc}\nThe file was sent; run the node again to finish.") from None
            time.sleep(2)
    clip_id = str(_first(done, "clip_id", "audio_id", "id") or _first(created, "clip_id", "audio_id") or "")
    if not clip_id:
        raise SunoError(f"Suno gave no song id for the upload: {json.dumps(done)[:300]}")
    remember_upload(digest, clip_id, title)
    print(f"[Suno] Upload: song {clip_id}, waiting for Suno to process it")
    clip = wait_for_clips([clip_id], "complete", wait_s, client)[0]
    if str(clip.get("status", "")).lower() in ("error", "failed"):
        raise SunoError(f"Suno couldn't process the upload: {clip.get('error') or clip.get('status')}")
    return clip_id, clip


class SunoUploadAudio:
    """Put your own audio in your Suno library, for Cover, Extend and Stems. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "title": ("STRING", {"default": "", "tooltip": "Title on suno.com. Empty = 'ComfyUI upload'."}),
                "format": (["mp3", "wav"], {"default": "mp3",
                           "tooltip": "How an AUDIO input is sent: mp3 (320 kbps, smaller) or wav (lossless)."}),
            },
            "optional": {
                "audio": ("AUDIO", {"tooltip": "Any ComfyUI audio, e.g. from Load Audio or Mozart."}),
                "file_path": ("STRING", {"default": "",
                              "tooltip": "Or the path of an audio file (mp3, wav, flac, m4a, ogg). "
                                         "Relative paths are looked up in ComfyUI's input folder."}),
                "max_wait_seconds": ("INT", {"default": 600, "min": 30, "max": 1800}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("clip_id", "title", "raw_json")
    FUNCTION = "run"
    CATEGORY = LIB_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Uploads audio to your suno.com library and outputs its clip id, so Cover, Extend, Stems "
                   "and Load Audio work on your own sound. Uploads spend no credits, and the same audio is "
                   "only uploaded once. Needs Suno's upload feature on your plan. Suno transcribes the lyrics.")

    def run(self, title: str, format: str, audio: dict | None = None, file_path: str = "",
            max_wait_seconds: int = 600):
        title = title.strip() or "ComfyUI upload"
        if audio is not None:
            data, ext = encode_audio(audio, format)
        elif file_path.strip():
            path = resolve_input_path(file_path.strip())
            ext = path.suffix.lower().lstrip(".")
            if ext not in CONTENT_TYPES:
                raise SunoError(f"Unsupported file type '.{ext}'. Use mp3, wav, flac, m4a or ogg.")
            data = path.read_bytes()
        else:
            raise SunoError("Connect an AUDIO input or set file_path.")
        clip_id, clip = upload_bytes(data, ext, title, wait_s=max_wait_seconds)
        text = f"Uploaded '{clip.get('title') or title}': {clip_id}"
        return {"ui": {"text": [text]},
                "result": (clip_id, str(clip.get("title") or title), json.dumps(clip, indent=2, ensure_ascii=False))}


def resolve_input_path(value: str) -> Path:
    path = Path(value.strip('"')).expanduser()
    if not path.is_absolute():
        try:
            import folder_paths  # type: ignore
            path = Path(folder_paths.get_input_directory()) / path
        except Exception:
            path = Path.cwd() / path
    if not path.is_file():
        raise SunoError(f"File not found: {path}")
    return path


# --------------------------------------------------------------- song info

def _blank_image():
    try:
        import torch
        return torch.zeros((1, 64, 64, 3))
    except ImportError:
        return None


def load_image(url: str):
    """Cover art as ComfyUI IMAGE ([1, H, W, 3] float 0-1); a black square when it can't be read."""
    try:
        import numpy as np
        import torch
        from PIL import Image

        img = Image.open(io.BytesIO(fetch_bytes(url))).convert("RGB")
        return torch.from_numpy(np.asarray(img).astype(np.float32) / 255.0)[None, ...]
    except Exception:
        return _blank_image()


class SunoSongInfo:
    """Title, lyrics, style, length, links and cover art of a song. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "clip_id": ("STRING", {"forceInput": True}),
                "song": ("INT", {"default": 1, "min": 1, "max": 50,
                                 "tooltip": "Which song when several ids come in."}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING", "FLOAT", "STRING", "IMAGE", "STRING")
    RETURN_NAMES = ("clip_id", "title", "lyrics", "style", "duration", "song_url", "cover_image", "raw_json")
    FUNCTION = "run"
    CATEGORY = LIB_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Reads a song's title, lyrics, style, length, suno.com link and cover image. Connect lyrics "
                   "and style to Generate (Custom) or Cover to reuse them. Spends no credits.")

    def run(self, clip_id: str, song: int):
        if not split_ids(clip_id):
            raise SunoError("No clip id given.")
        cid = pick_id(clip_id, song)
        try:
            clip = _g.shared_client().call_tool("audio-retrieve", {"id": cid})
        except MCPError as exc:
            raise SunoError(str(exc)) from None
        title = str(clip.get("title") or "")
        lyrics = str(clip_field(clip, "lyrics", "prompt") or "")
        style = str(clip_field(clip, "tags", "style") or "")
        try:
            duration = float(clip_field(clip, "duration") or 0.0)
        except (TypeError, ValueError):
            duration = 0.0
        song_url = str(clip.get("song_url") or "")
        image_url = clip_field(clip, "image_large_url", "image_url")
        image = load_image(image_url) if isinstance(image_url, str) and image_url.startswith("https://") \
            else _blank_image()
        text = f"{title or cid} ({round(duration)} s)\nStyle: {style or '-'}\n{song_url}"
        return {"ui": {"text": [text]},
                "result": (cid, title, lyrics, style, duration, song_url, image,
                           json.dumps(clip, indent=2, ensure_ascii=False))}


# ---------------------------------------------------------- voices, models

def _named_items(result: dict[str, Any], *keys: str) -> list[dict[str, Any]]:
    for key in keys + ("items", "data", "results"):
        if isinstance(result.get(key), list):
            return [i for i in result[key] if isinstance(i, dict) and i.get("id")]
    return library_items(result)


def _pick_named(items: list[dict[str, Any]], pick: int, ok=lambda i: True) -> tuple[dict[str, Any], str]:
    lines = []
    for n, it in enumerate(items, 1):
        name = it.get("name") or it.get("title") or it.get("display_name") or "(unnamed)"
        flags = [str(it[k]) for k in ("status",) if it.get(k)]
        if not ok(it):
            flags.append("not usable on your plan")
        lines.append(f"{n}. {name} | {it['id']}" + (f" ({', '.join(flags)})" if flags else ""))
    chosen = items[min(pick, len(items)) - 1]
    return chosen, "\n".join(lines)


class SunoVoice:
    """Pick one of your suno.com voices for Generate, Cover, Extend and Speech. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "collection": (["own", "loved"], {"default": "own",
                               "tooltip": "own = voices you made. loved = voices you saved or favorited."}),
                "query": ("STRING", {"default": "", "tooltip": "Find a voice by name or id. Empty = list them."}),
                "pick": ("INT", {"default": 1, "min": 1, "max": 50}),
            },
            "optional": {"refresh": ("INT", {"default": 0, "min": 0, "max": 2**31 - 1})},
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("voice_id", "list", "create_voice_url")
    FUNCTION = "run"
    CATEGORY = LIB_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Lists your suno.com voices and outputs one voice_id. With no voices, it gives the suno.com "
                   "link where you record and verify a new one. Spends no credits.")

    def run(self, collection: str, query: str, pick: int, refresh: int = 0):
        client = _g.shared_client()
        args: dict[str, Any] = {"collection": collection, "limit": 50}
        if query.strip():
            args["query"] = query.strip()
        try:
            items = _named_items(client.call_tool("voices-list", args), "voices")
        except MCPError as exc:
            raise SunoError(str(exc)) from None
        if not items:
            try:
                url = str(_first(client.call_tool("voices-start", {}), "url") or "")
            except MCPError:
                url = ""
            raise SunoError("No voices found" + (f" for '{query.strip()}'" if query.strip() else "")
                            + (f". Make one on suno.com: {url}" if url else ". Make one on suno.com first."))
        chosen, text = _pick_named(items, pick)
        if str(chosen.get("status", "ready")).lower() not in ("ready", "complete", ""):
            raise SunoError(f"Voice '{chosen.get('name')}' is not ready yet ({chosen.get('status')}).")
        return {"ui": {"text": [text]}, "result": (str(chosen["id"]), text, "")}


class SunoCustomModel:
    """Pick one of your suno.com custom models for Generate, Cover, Extend and Mashup. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "collection": (["own", "shared"], {"default": "own"}),
                "query": ("STRING", {"default": "", "tooltip": "Find a model by name. Empty = list them."}),
                "pick": ("INT", {"default": 1, "min": 1, "max": 50}),
            },
            "optional": {"refresh": ("INT", {"default": 0, "min": 0, "max": 2**31 - 1})},
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("custom_model_id", "list")
    FUNCTION = "run"
    CATEGORY = LIB_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Lists your suno.com custom models and outputs one custom_model_id. Leave 'model' empty on "
                   "the node you connect it to. Spends no credits.")

    def run(self, collection: str, query: str, pick: int, refresh: int = 0):
        client = _g.shared_client()
        args: dict[str, Any] = {"collection": collection, "limit": 50}
        if query.strip():
            args["query"] = query.strip()
        items: list[dict[str, Any]] = []
        try:
            for _ in range(10):  # a shared search can return short pages; follow them
                res = client.call_tool("custom-models-list", args)
                items += _named_items(res, "models", "custom_models")
                cursor = res.get("next_cursor")
                if not cursor or len(items) >= 50:
                    break
                args["cursor"] = cursor
        except MCPError as exc:
            raise SunoError(str(exc)) from None
        if not items:
            raise SunoError("No custom models found" + (f" for '{query.strip()}'." if query.strip() else "."))
        chosen, text = _pick_named(items, pick, ok=lambda i: i.get("can_use", True) is not False)
        if chosen.get("can_use") is False:
            raise SunoError(f"Model '{chosen.get('name')}' needs a suno.com plan that includes it.")
        return {"ui": {"text": [text]}, "result": (str(chosen["id"]), text)}


NODE_CLASS_MAPPINGS = {
    "SunoVoice": SunoVoice,
    "SunoCustomModel": SunoCustomModel,
    "SunoLibrary": SunoLibrary,
    "SunoUploadAudio": SunoUploadAudio,
    "SunoSongInfo": SunoSongInfo,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "SunoVoice": "Suno Voice",
    "SunoCustomModel": "Suno Custom Model",
    "SunoLibrary": "Suno Library",
    "SunoUploadAudio": "Suno Upload Audio",
    "SunoSongInfo": "Suno Song Info",
}
