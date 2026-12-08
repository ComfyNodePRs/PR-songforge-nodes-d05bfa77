"""Free Mozart helper nodes: lyrics, song details, library, cover art and limits.

None of these spend credits. Lyrics and cover art still count toward Mozart's
daily limits (500 lyrics and 300 cover images a day on API plans), so they use
the same idempotency key scheme as the paid nodes: the same inputs and
``run_number`` replay the first answer instead of making a new one.
"""

from __future__ import annotations

import io
import json
from typing import Any

from .generate import RUN_NUMBER_FIXED, RUN_NUMBER_INPUT, fetch_bytes
from .mozart import CATEGORY, HAS_KEY, SONG_INPUT, WAIT_INPUT, _clean, _job_result, _pick, client
from .mozart_client import MozartError, idempotency_key

LIBRARY_CATEGORY = f"{CATEGORY}/library"


def _has_key_opt():
    return ("BOOLEAN", {"forceInput": True,
                        "tooltip": "Connect from Mozart API Key so this runs after the key is saved."})


def song_summary(song: dict[str, Any]) -> str:
    dur = song.get("duration_seconds")
    lines = [f"{song.get('title') or '(untitled)'} ({song.get('id')})",
             f"Status: {song.get('status')}" + (f", {float(dur):.0f} s" if isinstance(dur, (int, float)) else "")
             + (f", model {song['model']}" if song.get("model") else "")
             + (f", {song['visibility']}" if song.get("visibility") else "")]
    if song.get("app_url"):
        lines.append(f"Open in Mozart: {song['app_url']}")
    if song.get("prompt"):
        lines.append(f"Prompt: {song['prompt']}")
    return "\n".join(lines)


def decode_image(data: bytes):
    """Bytes -> ComfyUI IMAGE ([1, H, W, 3] float 0-1). A numpy array outside ComfyUI (tests)."""
    import numpy as np
    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        arr = np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0
    try:
        import torch

        return torch.from_numpy(arr).unsqueeze(0)
    except ImportError:
        return arr[None, ...]


def show_image(data: bytes, name: str) -> dict[str, str]:
    """Save the picture to ComfyUI's temp folder so the node can show it."""
    from pathlib import Path
    import re

    try:
        import folder_paths  # type: ignore
        base = folder_paths.get_temp_directory()
    except Exception:
        base = "temp"
    ext = "png" if data[:4] == b"\x89PNG" else ("webp" if data[8:12] == b"WEBP" else "jpg")
    folder = Path(base) / "mozart"
    folder.mkdir(parents=True, exist_ok=True)
    filename = re.sub(r"[^A-Za-z0-9_-]+", "_", name)[:60] + "." + ext
    (folder / filename).write_bytes(data)
    return {"filename": filename, "subfolder": "mozart", "type": "temp"}


# -------------------------------------------------------------------- lyrics

class MozartLyrics:
    """Write lyrics and a title from a short prompt. Free (counts toward 500 a day)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "prompt": ("STRING", {"multiline": True, "default": "A song about driving home at night",
                                      "tooltip": "What the song is about, and the mood."}),
                "run_number": RUN_NUMBER_INPUT,
            },
            "optional": {
                "language": ("STRING", {"default": "", "tooltip": "Optional, e.g. English, Danish, da."}),
                "has_key": HAS_KEY,
            },
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("lyrics", "title")
    FUNCTION = "run"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Writes lyrics and a title with Mozart (free). Connect lyrics and title to Mozart Generate. "
                   "Same prompt + same run_number gives the same lyrics back.")

    def run(self, prompt: str, run_number: int, language: str = "", has_key: bool | None = None):
        prompt = _clean(prompt)
        if not prompt:
            raise MozartError("Write a prompt for the lyrics.")
        body: dict[str, Any] = {"prompt": prompt}
        if _clean(language):
            body["language"] = _clean(language)[:35]
        res = client().post("lyrics", body, idem=idempotency_key("lyrics", body, run_number))
        lyrics = str(res.get("lyrics") or "")
        title = str(res.get("title") or "")
        if not lyrics:
            raise MozartError(f"Mozart wrote no lyrics: {json.dumps(res)[:300]}")
        print(f"[Mozart] Lyrics: '{title}', {len(lyrics)} characters")
        return {"ui": {"text": [(f"{title}\n\n" if title else "") + lyrics]}, "result": (lyrics, title)}


# --------------------------------------------------------------- song details

class MozartSongInfo:
    """Read a song's details: title, lyrics, prompt, length, link. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"song_id": ("STRING", {"forceInput": True}), "song": SONG_INPUT},
            "optional": {"has_key": _has_key_opt()},
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING", "FLOAT", "STRING", "STRING")
    RETURN_NAMES = ("title", "lyrics", "prompt", "duration_seconds", "summary", "song_json")
    FUNCTION = "run"
    CATEGORY = LIBRARY_CATEGORY
    OUTPUT_NODE = True

    @classmethod
    def IS_CHANGED(cls, **_):
        return float("nan")  # a song changes while it generates, or after mastering

    def run(self, song_id: str, song: int, has_key: bool | None = None):
        sid = _pick(song_id, song)
        info = client().get(f"songs/{sid}")
        summary = song_summary(info)
        dur = info.get("duration_seconds")
        return {"ui": {"text": [summary]},
                "result": (str(info.get("title") or ""), str(info.get("lyrics") or ""),
                           str(info.get("prompt") or ""), float(dur) if isinstance(dur, (int, float)) else 0.0,
                           summary, json.dumps(info, indent=2, ensure_ascii=False))}


class MozartLibrary:
    """List your Mozart songs, newest first, and pick one by number. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "pick": ("INT", {"default": 1, "min": 1, "max": 100,
                                 "tooltip": "Which song to output: 1 = newest."}),
                "count": ("INT", {"default": 20, "min": 1, "max": 100, "tooltip": "How many songs to list."}),
                "source": (["any", "api", "mcp", "cli"], {"default": "any",
                           "tooltip": "Only songs started this way. 'api' = made by these nodes."}),
                "refresh": ("INT", {"default": 0, "min": 0, "max": 2**31 - 1,
                                    "tooltip": "Change to list again."}),
            },
            "optional": {"project_id": ("STRING", {"default": ""}), "has_key": _has_key_opt()},
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("song_id", "song_ids", "listing")
    FUNCTION = "run"
    CATEGORY = LIBRARY_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Lists your Mozart songs so you can load, cover, split or edit an old one "
                   "without generating again.")

    def run(self, pick: int, count: int, source: str, refresh: int, project_id: str = "",
            has_key: bool | None = None):
        params: dict[str, Any] = {"limit": int(count)}
        if source != "any":
            params["source"] = source
        if _clean(project_id):
            params["project_id"] = _clean(project_id)
        res = client().get("songs", **params)
        songs = [s for s in res.get("data") or [] if isinstance(s, dict)]
        if not songs:
            raise MozartError("No Mozart songs found" + (f" for source '{source}'." if source != "any" else "."))
        lines = []
        for n, s in enumerate(songs, 1):
            dur = s.get("duration_seconds")
            lines.append(f"{n}. {s.get('title') or '(untitled)'} - {s.get('status')}"
                         + (f", {float(dur):.0f} s" if isinstance(dur, (int, float)) else "")
                         + f", {str(s.get('created_at') or '')[:16].replace('T', ' ')} ({s.get('id')})")
        listing = "\n".join(lines)
        chosen = songs[min(int(pick), len(songs)) - 1]
        return {"ui": {"text": [listing]},
                "result": (str(chosen.get("id")), ",".join(str(s.get("id")) for s in songs), listing)}


# ------------------------------------------------------------------ cover art

class MozartCoverArt:
    """Make new cover art for a song and load it as an IMAGE. Free (counts toward 300 a day)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "song_id": ("STRING", {"forceInput": True}),
                "song": SONG_INPUT,
                "mode": (["make new", "load current"], {"default": "make new",
                         "tooltip": "'load current' only loads the song's existing cover."}),
                "run_number": RUN_NUMBER_FIXED,
                "max_wait_seconds": WAIT_INPUT,
            },
            "optional": {
                "prompt": ("STRING", {"multiline": True, "default": "",
                                      "tooltip": "The look you want. Empty = Mozart decides."}),
                "has_key": HAS_KEY,
            },
        }

    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("image", "image_url")
    FUNCTION = "run"
    CATEGORY = LIBRARY_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = "Makes cover art for a Mozart song (replaces its cover) or loads the current one."

    def run(self, song_id: str, song: int, mode: str, run_number: int, max_wait_seconds: int,
            prompt: str = "", has_key: bool | None = None):
        sid = _pick(song_id, song)
        c = client()
        info = c.wait_song(sid, max_wait_seconds)
        if mode == "load current":
            url = str(info.get("cover_art_url") or "")
            if not url:
                raise MozartError("This song has no cover art yet. Use 'make new'.")
        else:
            body: dict[str, Any] = {}
            if _clean(prompt):
                body["prompt"] = _clean(prompt)
            path = f"songs/{sid}/cover-art"
            res = c.post(path, body, idem=idempotency_key(path, body, run_number))
            job_id = str((res.get("job") or {}).get("id") or "")
            if not job_id:
                raise MozartError(f"Mozart started no cover art job: {json.dumps(res)[:300]}")
            job = _job_result(c.wait_jobs([job_id], "complete", max_wait_seconds)[0])
            imgs = [o for o in job.get("outputs") or [] if isinstance(o, dict) and o.get("type") == "image"
                    and o.get("url")]
            if not imgs:
                try:  # The job reply can come back short; ask again (free).
                    job = c.get(f"jobs/{job_id}")
                    imgs = [o for o in job.get("outputs") or [] if isinstance(o, dict)
                            and o.get("type") == "image" and o.get("url")]
                except MozartError:
                    pass
            if imgs:
                url = str(imgs[0]["url"])
            else:
                url = str(c.get(f"songs/{sid}").get("cover_art_url") or "")
            if not url:
                raise MozartError(f"The cover art job finished without an image: {json.dumps(job)[:300]}")
        print(f"[Mozart] Cover Art: loading {url[:80]}")
        data = fetch_bytes(url)
        image = decode_image(data)
        ui = {"text": [f"Cover art for {info.get('title') or sid}"],
              "images": [show_image(data, f"cover_{sid}")]}
        return {"ui": ui, "result": (image, url)}


# ---------------------------------------------------------------------- limits

LIMIT_LABELS = {
    "keyDailyCredits": "Credits today (this key)", "songs.hour": "Song runs this hour",
    "songs.day": "Song runs today", "songs.month": "Song runs this month", "stemSplits": "Stem splits today",
    "audioToMidi": "MIDI conversions today", "mastering": "Masters today", "lyrics": "Lyrics today",
    "coverArt": "Cover art today", "uploadFiles": "Uploads today", "uploadBytes": "Upload size today",
    "downloadLinks": "Download links today", "concurrentJobs": "Jobs running now",
    "requests.write": "Write requests this minute", "requests.read": "Read requests this minute",
    "jobWaits": "Open waits now", "oneShotSamples": "One-shot samples today",
    "personasCreated": "Personas today", "projectsStartedByKeys": "Projects started today",
    "keysCreated": "API keys created today",
}
HEADLINE = ("keyDailyCredits", "songs.day", "songs.hour", "stemSplits", "audioToMidi", "concurrentJobs")


def _fmt(name: str, n: Any) -> str:
    if name == "uploadBytes" and isinstance(n, (int, float)):
        return f"{n / 2**30:.1f} GiB"
    return f"{n:g}" if isinstance(n, float) else str(n)


def _when(resets_at: Any) -> str:
    text = str(resets_at or "")
    return f" (resets {text[:16].replace('T', ' ')} UTC)" if text else ""


def _limit_line(it: dict[str, Any]) -> str:
    name = str(it.get("name") or "?")
    used, limit, left = it.get("used"), it.get("limit"), it.get("remaining")
    line = f"{LIMIT_LABELS.get(name, name)}: {_fmt(name, used)} of {_fmt(name, limit)} used"
    if left is not None:
        line += f", {_fmt(name, left)} left"
    return line + (_when(it.get("resets_at")) if it.get("window") == "day" else "")


def summarize_limits(res: dict[str, Any], used_only: bool = False) -> str:
    """Readable summary of GET /limits: the limits that matter most first, then the rest."""
    items = [it for it in (res.get("limits") or res.get("data") or []) if isinstance(it, dict)]
    if not items:
        return json.dumps(res)[:500]
    by_name = {str(it.get("name")): it for it in items}
    lines = [_limit_line(by_name[n]) for n in HEADLINE if n in by_name]
    rest = [it for it in items if str(it.get("name")) not in HEADLINE and (it.get("used") or not used_only)]
    if rest:
        lines.append("")
        lines += [_limit_line(it) for it in rest]
    elif used_only:
        lines += ["", "Nothing else used yet."]
    return "\n".join(lines)


class MozartLimits:
    """Show Mozart's limits and how much of each you have used today. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"refresh": ("INT", {"default": 0, "min": 0, "max": 2**31 - 1}),
                             "show": (["used only", "all"], {"default": "used only",
                                      "tooltip": "The main limits are always shown; 'used only' hides "
                                                 "the other limits you haven't touched today."})},
                "optional": {"has_key": _has_key_opt()}}

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("summary", "raw_json")
    FUNCTION = "run"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True

    def run(self, refresh: int, show: str = "used only", has_key: bool | None = None):
        res = client().get("limits")
        summary = summarize_limits(res, used_only=show == "used only")
        return {"ui": {"text": [summary]}, "result": (summary, json.dumps(res, indent=2, ensure_ascii=False))}


NODE_CLASS_MAPPINGS = {
    "MozartLyrics": MozartLyrics,
    "MozartSongInfo": MozartSongInfo,
    "MozartLibrary": MozartLibrary,
    "MozartCoverArt": MozartCoverArt,
    "MozartLimits": MozartLimits,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "MozartLyrics": "Mozart Lyrics",
    "MozartSongInfo": "Mozart Song Info",
    "MozartLibrary": "Mozart Library",
    "MozartCoverArt": "Mozart Cover Art",
    "MozartLimits": "Mozart Limits",
}

