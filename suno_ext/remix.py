"""Extend, join (full song), cover and stems nodes."""

from __future__ import annotations

import json
import time
from typing import Any

from . import generate as _g
from .generate import (CATEGORY, RUN_NUMBER_FIXED, SunoError, create_songs, idempotency_key,
                       pick_id, wait_for_clips)
from .mcp_client import MCPError

SONG_INPUT = ("INT", {"default": 1, "min": 1, "max": 24,
                      "tooltip": "Which song when several ids come in (Suno makes 2 per run)."})
SLIDER = ("FLOAT", {"default": -1.0, "min": -1.0, "max": 1.0, "step": 0.05,
                    "tooltip": "-1 = Suno's default. 0-1 otherwise. Needs advanced controls on your plan."})

STEM_PARTS = ["vocals", "instrumental", "backing vocals", "drums", "bass", "guitar", "keyboard",
              "percussion", "strings", "synth", "fx", "brass", "woodwinds"]


def _common_args(args: dict[str, Any], *, lyrics="", style="", title="", exclude="", model="",
                 duration_seconds=0, weirdness=-1.0, style_influence=-1.0, audio_influence=-1.0,
                 workspace_id="") -> dict[str, Any]:
    if (lyrics or "").strip():
        args["lyrics"] = lyrics.strip()
    if (style or "").strip():
        args["style"] = style.strip()
    if (title or "").strip():
        args["title"] = title.strip()
    if (exclude or "").strip():
        args["negative_style"] = exclude.strip()
    if (model or "").strip():
        args["model"] = model.strip()
    if duration_seconds:
        if not 15 <= duration_seconds <= 360:
            raise SunoError("duration_seconds must be 0 (auto) or 15-360.")
        args["duration"] = int(duration_seconds)
    controls = {k: round(float(v), 3) for k, v in (("weirdness", weirdness), ("style_influence", style_influence),
                                                   ("audio_influence", audio_influence)) if v is not None and v >= 0}
    if controls:
        args["controls"] = controls
    if (workspace_id or "").strip():
        args["workspace_id"] = workspace_id.strip()
    return args


def _optional_shared() -> dict[str, Any]:
    return {
        "lyrics": ("STRING", {"multiline": True, "default": ""}),
        "style": ("STRING", {"multiline": True, "default": ""}),
        "title": ("STRING", {"default": ""}),
        "exclude": ("STRING", {"multiline": True, "default": "",
                               "tooltip": "Needs advanced controls on your plan."}),
        "model": ("STRING", {"default": "", "tooltip": "Leave empty for your plan's default model."}),
        "duration_seconds": ("INT", {"default": 0, "min": 0, "max": 360, "tooltip": "0 = let Suno choose."}),
        "audio_influence": SLIDER,
        "style_influence": SLIDER,
        "weirdness": SLIDER,
        "workspace_id": ("STRING", {"default": ""}),
    }


RESULT_TYPES = ("STRING", "STRING", "STRING", "STRING")
RESULT_NAMES = ("clip_ids", "clip_id_1", "clip_id_2", "raw_json")


class SunoExtend:
    """Continue a song from a point in time. Spends credits. The result holds only the new part:
    connect it to Suno Full Song to get the whole track."""

    @classmethod
    def INPUT_TYPES(cls):
        opt = _optional_shared()
        opt["lyrics"] = ("STRING", {"multiline": True, "default": "",
                                    "tooltip": "Empty = Suno continues the song's own lyrics."})
        opt["instrumental"] = (["match source", "instrumental", "with vocals"], {"default": "match source"})
        return {
            "required": {
                "clip_id": ("STRING", {"forceInput": True}),
                "song": SONG_INPUT,
                "continue_at": ("FLOAT", {"default": 0.0, "min": 0.0, "max": 1200.0, "step": 0.5,
                                          "tooltip": "Seconds into the song to continue from. 0 = from the end."}),
                "run_number": RUN_NUMBER_FIXED,
            },
            "optional": opt,
        }

    RETURN_TYPES = RESULT_TYPES
    RETURN_NAMES = RESULT_NAMES
    FUNCTION = "run"
    CATEGORY = f"{CATEGORY}/edit"
    OUTPUT_NODE = True
    DESCRIPTION = ("Extends a finished song (Suno Extend). Spends credits. Each result is only the "
                   "continuation; use Suno Full Song to join it with the original.")

    def run(self, clip_id: str, song: int, continue_at: float, run_number: int,
            instrumental: str = "match source", **kw):
        cid = pick_id(clip_id, song)
        source = wait_for_clips([cid], "complete", 600)[0]
        if continue_at <= 0:
            dur = source.get("duration") or (source.get("metadata") or {}).get("duration")
            if not dur:
                raise SunoError("Suno didn't report the song's length. Set continue_at yourself.")
            continue_at = max(0.4, float(dur) - 0.5)
        args: dict[str, Any] = {"id": cid, "continue_at": round(float(continue_at), 2)}
        if instrumental == "instrumental":
            args["instrumental"] = True
        elif instrumental == "with vocals":
            args["instrumental"] = False
        _common_args(args, **kw)
        return create_songs(args, run_number, label="Extend", tool="audio-extensions-create")


class SunoFullSong:
    """Join an extension with everything it continues into one track. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"clip_id": ("STRING", {"forceInput": True,
                                                    "tooltip": "The last extension in the chain."}),
                             "song": SONG_INPUT}}

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("clip_id", "raw_json")
    FUNCTION = "run"
    CATEGORY = f"{CATEGORY}/edit"
    OUTPUT_NODE = True
    DESCRIPTION = "Joins an extension chain (source + extensions) into one song. Free; joining again returns the same song."

    def run(self, clip_id: str, song: int):
        cid = pick_id(clip_id, song)
        wait_for_clips([cid], "complete", 600)
        args = {"id": cid, "idempotency_key": idempotency_key({"tool": "audio-full-song", "id": cid}, 1)}
        print(f"[Suno] Full Song: joining the chain that ends with {cid}")
        try:
            result = _g.shared_client().call_tool("audio-full-song", args)
        except MCPError as exc:
            raise SunoError(str(exc)) from None
        new_id = str(result.get("id") or result.get("clip_id") or "")
        if not new_id:
            raise SunoError(f"Suno gave no id for the joined song: {json.dumps(result)[:300]}")
        return {"ui": {"text": [f"Full song: {new_id}"]},
                "result": (new_id, json.dumps(result, indent=2, ensure_ascii=False))}


class SunoCover:
    """Cover a finished song in a new style. Spends credits (2 songs per run)."""

    @classmethod
    def INPUT_TYPES(cls):
        opt = _optional_shared()
        opt["lyrics"] = ("STRING", {"multiline": True, "default": "",
                                    "tooltip": "Lyrics to sing. Empty = instrumental cover (Suno doesn't "
                                               "carry the original lyrics over)."})
        return {
            "required": {
                "clip_id": ("STRING", {"forceInput": True}),
                "song": SONG_INPUT,
                "style": ("STRING", {"multiline": True, "default": "",
                                     "tooltip": "The new style or genre."}),
                "run_number": RUN_NUMBER_FIXED,
            },
            "optional": {k: v for k, v in opt.items() if k != "style"},
        }

    RETURN_TYPES = RESULT_TYPES
    RETURN_NAMES = RESULT_NAMES
    FUNCTION = "run"
    CATEGORY = f"{CATEGORY}/edit"
    OUTPUT_NODE = True
    DESCRIPTION = "Makes a cover of a finished song with a new style (Suno Cover). Spends credits."

    def run(self, clip_id: str, song: int, style: str, run_number: int, **kw):
        cid = pick_id(clip_id, song)
        wait_for_clips([cid], "complete", 600)
        args: dict[str, Any] = {"id": cid}
        _common_args(args, style=style, **kw)
        return create_songs(args, run_number, label="Cover", tool="audio-covers-create")


def stems_from_group(group: dict[str, Any]) -> list[dict[str, Any]]:
    for key in ("stems", "items", "clips"):
        if isinstance(group.get(key), list):
            return [s for s in group[key] if isinstance(s, dict)]
    return []


def stem_part(stem: dict[str, Any]) -> str:
    for key in ("stem", "part", "name", "type", "kind", "label", "title"):
        v = stem.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip().lower().replace("_", " ")
    return ""


def stem_id(stem: dict[str, Any]) -> str:
    return str(stem.get("audio_id") or stem.get("clip_id") or stem.get("id") or "")


def find_stem(stems: list[dict[str, Any]], part: str, take: int) -> dict[str, Any] | None:
    part = part.lower()
    matches = [s for s in stems if stem_part(s) == part] or \
              [s for s in stems if part in stem_part(s) and not (part == "vocals" and "backing" in stem_part(s))]
    if not matches:
        return None
    by_take = [s for s in matches if str(s.get("take", "")) == str(take)]
    if by_take:
        return by_take[0]
    return matches[min(take, len(matches)) - 1]


class SunoStems:
    """Split a finished song into stems. Costs Suno credits: 10 for 'two', 50 for 'twelve'."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "clip_id": ("STRING", {"forceInput": True}),
                "song": SONG_INPUT,
                "mode": (["two", "twelve"], {"default": "two",
                         "tooltip": "two = vocals + instrumental (10 credits). twelve = 12 parts (50 credits). "
                                    "Each comes in two takes."}),
                "run_number": RUN_NUMBER_FIXED,
                "max_wait_seconds": ("INT", {"default": 600, "min": 30, "max": 1800}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("stems_json", "stem_ids", "summary")
    FUNCTION = "run"
    CATEGORY = f"{CATEGORY}/edit"
    OUTPUT_NODE = True
    DESCRIPTION = ("Splits a song into stems (Suno Get Stems). Costs credits: 10 for 'two', 50 for 'twelve'. "
                   "Use Suno Pick Stem + Suno Load Audio to get each part.")

    def run(self, clip_id: str, song: int, mode: str, run_number: int, max_wait_seconds: int,
            sleep=time.sleep):
        cid = pick_id(clip_id, song)
        client = _g.shared_client()
        wait_for_clips([cid], "complete", 600, client)
        args = {"id": cid, "mode": mode}
        args["idempotency_key"] = idempotency_key({"tool": "audio-stems-create", **args}, run_number)
        print(f"[Suno] Stems: splitting {cid} ({mode})")
        try:
            group = client.call_tool("audio-stems-create", args)
        except MCPError as exc:
            raise SunoError(str(exc)) from None
        group_id = str(group.get("group_id") or group.get("id") or "")
        if not group_id:
            raise SunoError(f"Suno gave no stem group id: {json.dumps(group)[:300]}")
        deadline = time.monotonic() + max_wait_seconds
        while str(group.get("status", "pending")).lower() == "pending":
            if time.monotonic() >= deadline:
                raise SunoError(f"Stems not ready after {max_wait_seconds} s. Run again (same run_number) "
                                "to keep waiting without paying again.")
            sleep(5)
            group = client.call_tool("audio-stems-retrieve", {"id": cid, "group_id": group_id})
        stems = stems_from_group(group)
        status = str(group.get("status", "")).lower()
        if status == "error" or not stems:
            raise SunoError(f"Stem split failed: {json.dumps(group)[:300]}")
        lines = [f"Stem group {group_id}: {status}"]
        lines += [f"take {s.get('take', '?')} {stem_part(s) or '?'}: {stem_id(s)}" for s in stems]
        summary = "\n".join(lines)
        print(f"[Suno] Stems: {len(stems)} stems ({status})")
        return {"ui": {"text": [summary]},
                "result": (json.dumps(group, indent=2, ensure_ascii=False),
                           ",".join(stem_id(s) for s in stems), summary)}


class SunoPickStem:
    """Pick one stem (part + take) from Suno Stems for Suno Load Audio."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "stems_json": ("STRING", {"forceInput": True}),
                "part": (STEM_PARTS, {"default": "vocals"}),
                "take": ("INT", {"default": 1, "min": 1, "max": 2}),
            }
        }

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("clip_id",)
    FUNCTION = "run"
    CATEGORY = f"{CATEGORY}/edit"

    def run(self, stems_json: str, part: str, take: int):
        try:
            group = json.loads(stems_json)
        except ValueError:
            raise SunoError("stems_json must come from Suno Stems.") from None
        stems = stems_from_group(group)
        stem = find_stem(stems, part, take)
        if not stem or not stem_id(stem):
            have = sorted({stem_part(s) for s in stems})
            raise SunoError(f"No '{part}' stem in this split. It has: {', '.join(have) or 'nothing'}.")
        return (stem_id(stem),)


NODE_CLASS_MAPPINGS = {
    "SunoExtend": SunoExtend,
    "SunoFullSong": SunoFullSong,
    "SunoCover": SunoCover,
    "SunoStems": SunoStems,
    "SunoPickStem": SunoPickStem,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "SunoExtend": "Suno Extend",
    "SunoFullSong": "Suno Full Song (join)",
    "SunoCover": "Suno Cover",
    "SunoStems": "Suno Stems",
    "SunoPickStem": "Suno Pick Stem",
}
