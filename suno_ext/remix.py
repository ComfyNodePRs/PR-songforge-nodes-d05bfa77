"""Extend, join (full song), cover and stems nodes."""

from __future__ import annotations

import json
import re
import time
from typing import Any

from . import generate as _g
from .generate import (CATEGORY, CUSTOM_MODEL_INPUT, DRY_RUN, MAX_MODE, RUN_NUMBER_FIXED, VOICE_INPUT, SunoError,
                       add_identity, create_songs, dry_run_text, idempotency_key, pick_id, skip_output,
                       wait_for_clips)
from .mcp_client import MCPError

SONG_INPUT = ("INT", {"default": 1, "min": 1, "max": 24,
                      "tooltip": "Which song when several ids come in (Suno makes 2 per run)."})
SLIDER = ("FLOAT", {"default": -1.0, "min": -1.0, "max": 1.0, "step": 0.05,
                    "tooltip": "-1 = Suno's default. 0-1 otherwise. Needs advanced controls on your plan."})

VARIETY = ("INT", {"default": -1, "min": -1, "max": 4,
                    "tooltip": "-1 = Suno's default. 0 Off, 1 Normal, 2 High, 3 Extra, 4 Max."})

STEM_PARTS = ["vocals", "instrumental", "backing vocals", "drums", "bass", "guitar", "keyboard",
              "percussion", "strings", "synth", "fx", "brass", "woodwinds"]
# Other spellings seen for the same parts (suno.com titles, API names).
_PART_ALIASES = {"backing vocal": "backing vocals", "backing_vocals": "backing vocals",
                 "backingvocals": "backing vocals", "back vocals": "backing vocals",
                 "lead vocals": "vocals", "lead vocal": "vocals", "vocal": "vocals", "voice": "vocals",
                 "inst": "instrumental", "instrumentals": "instrumental", "accompaniment": "instrumental",
                 "keys": "keyboard", "keyboards": "keyboard", "piano": "keyboard", "drum": "drums",
                 "synths": "synth", "effects": "fx", "sfx": "fx", "woodwind": "woodwinds",
                 "string": "strings", "guitars": "guitar"}
STEM_DONE = ("complete", "partial", "error", "failed")


def _common_args(args: dict[str, Any], *, lyrics="", style="", title="", exclude="", model="",
                 duration_seconds=0, weirdness=-1.0, style_influence=-1.0, audio_influence=-1.0,
                 variety=-1, workspace_id="") -> dict[str, Any]:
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
    if variety is not None and int(variety) >= 0:
        controls["variety"] = int(variety)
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


def clip_duration(clip: dict[str, Any]) -> float | None:
    dur = clip.get("duration") or (clip.get("metadata") or {}).get("duration")
    try:
        return float(dur) if dur else None
    except (TypeError, ValueError):
        return None


def wait_source(cid: str, client=None) -> dict[str, Any]:
    """Wait until the source song is complete; stop before any paid call if it failed."""
    clip = wait_for_clips([cid], "complete", 600, client)[0]
    status = str(clip.get("status", "")).lower()
    if status in ("error", "failed") or clip.get("error"):
        raise SunoError(f"Song {cid} failed on Suno ({clip.get('error') or status}); pick another one.")
    return clip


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
        opt["variety"] = VARIETY  # new inputs go last, so workflows saved before them still line up
        opt["dry_run"] = DRY_RUN
        opt["max_mode"] = MAX_MODE
        opt["voice_id"] = VOICE_INPUT
        opt["custom_model_id"] = CUSTOM_MODEL_INPUT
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
            instrumental: str = "match source", dry_run: bool = False, max_mode: bool = False,
            voice_id: str = "", custom_model_id: str = "", **kw):
        cid = pick_id(clip_id, song)
        source = wait_source(cid)
        dur = clip_duration(source)
        if continue_at <= 0:
            if not dur:
                raise SunoError("Suno didn't report the song's length. Set continue_at yourself.")
            continue_at = max(0.4, dur - 0.5)
        elif dur and continue_at > dur:
            raise SunoError(f"continue_at ({continue_at} s) is past the end of the song ({dur:.1f} s).")
        args: dict[str, Any] = {"id": cid, "continue_at": round(float(continue_at), 2)}
        if instrumental == "instrumental":
            args["instrumental"] = True
        elif instrumental == "with vocals":
            args["instrumental"] = False
        _common_args(args, **kw)
        add_identity(args, voice_id, custom_model_id, max_mode)
        return create_songs(args, run_number, label="Extend", tool="audio-extensions-create", dry_run=dry_run)


def joined_id(result: dict[str, Any]) -> str:
    """The joined song's id: the reply is the new clip (`id`), or names it some other way."""
    for key in ("id", "clip_id", "audio_id"):
        if result.get(key):
            return str(result[key])
    for key in ("clip_ids", "clips"):
        items = result.get(key)
        if isinstance(items, list) and items:
            first = items[0]
            return str(first.get("id", "") if isinstance(first, dict) else first)
    return ""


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
        wait_source(cid)
        args = {"id": cid, "idempotency_key": idempotency_key({"tool": "audio-full-song", "id": cid}, 1)}
        print(f"[Suno] Full Song: joining the chain that ends with {cid}")
        try:
            result = _g.shared_client().call_tool("audio-full-song", args)
        except MCPError as exc:
            raise SunoError(str(exc)) from None
        new_id = joined_id(result)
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
            "optional": {**{k: v for k, v in opt.items() if k != "style"}, "variety": VARIETY,
                         "dry_run": DRY_RUN, "max_mode": MAX_MODE, "voice_id": VOICE_INPUT,
                         "custom_model_id": CUSTOM_MODEL_INPUT},
        }

    RETURN_TYPES = RESULT_TYPES
    RETURN_NAMES = RESULT_NAMES
    FUNCTION = "run"
    CATEGORY = f"{CATEGORY}/edit"
    OUTPUT_NODE = True
    DESCRIPTION = "Makes a cover of a finished song with a new style (Suno Cover). Spends credits."

    def run(self, clip_id: str, song: int, style: str, run_number: int, dry_run: bool = False,
            max_mode: bool = False, voice_id: str = "", custom_model_id: str = "", **kw):
        cid = pick_id(clip_id, song)
        wait_source(cid)
        args: dict[str, Any] = {"id": cid}
        _common_args(args, style=style, **kw)
        add_identity(args, voice_id, custom_model_id, max_mode)
        return create_songs(args, run_number, label="Cover", tool="audio-covers-create", dry_run=dry_run)


def stems_from_group(group: dict[str, Any]) -> list[dict[str, Any]]:
    for key in ("stems", "items", "clips"):
        if isinstance(group.get(key), list):
            return [s for s in group[key] if isinstance(s, dict)]
    return []


def normalize_part(text: str) -> str:
    """Map a stem's label to one of STEM_PARTS ('' when none fits).

    Takes the longest known part named in the text, so 'Backing Vocals' is not 'vocals'
    and 'My Song (Drums)' is 'drums'."""
    t = re.sub(r"[_\-]+", " ", (text or "").lower()).strip()
    if t in STEM_PARTS:
        return t
    if t in _PART_ALIASES:
        return _PART_ALIASES[t]
    best = ""
    for name in list(STEM_PARTS) + list(_PART_ALIASES):
        if len(name) > len(best) and re.search(rf"(?<![a-z]){re.escape(name)}(?![a-z])", t):
            best = name
    return _PART_ALIASES.get(best, best)


_PART_KEYS = ("stem", "part", "stem_type", "stem_name", "name", "instrument", "type", "kind", "label", "title")


def stem_part(stem: dict[str, Any]) -> str:
    for key in _PART_KEYS:
        v = stem.get(key)
        if isinstance(v, str) and normalize_part(v):
            return normalize_part(v)
    return ""


def stem_id(stem: dict[str, Any]) -> str:
    return str(stem.get("audio_id") or stem.get("clip_id") or stem.get("id") or "")


def stem_failed(stem: dict[str, Any]) -> bool:
    return str(stem.get("status", "")).lower() in ("error", "failed") or bool(stem.get("error"))


def find_stem(stems: list[dict[str, Any]], part: str, take: int) -> dict[str, Any] | None:
    """The stem for `part` in take `take` (1 or 2), whether Suno numbers takes 0/1 or 1/2."""
    matches = [s for s in stems if stem_part(s) == part.lower() and stem_id(s)]
    if not matches:
        return None
    takes = sorted({str(s.get("take")) for s in matches if s.get("take") is not None},
                   key=lambda v: (not v.lstrip("-").isdigit(), int(v) if v.lstrip("-").isdigit() else 0, v))
    if takes:
        wanted = takes[min(take, len(takes)) - 1]
        matches = [s for s in matches if str(s.get("take")) == wanted] or matches
    elif len(matches) > 1:
        matches = [matches[min(take, len(matches)) - 1]]
    return matches[0]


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
            "optional": {"dry_run": DRY_RUN},
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("stems_json", "stem_ids", "summary")
    FUNCTION = "run"
    CATEGORY = f"{CATEGORY}/edit"
    OUTPUT_NODE = True
    DESCRIPTION = ("Splits a song into stems (Suno Get Stems). Costs credits: 10 for 'two', 50 for 'twelve'. "
                   "Use Suno Pick Stem + Suno Load Audio to get each part.")

    def run(self, clip_id: str, song: int, mode: str, run_number: int, max_wait_seconds: int,
            dry_run: bool = False, sleep=time.sleep):
        cid = pick_id(clip_id, song)
        client = _g.shared_client()
        wait_source(cid, client)
        if dry_run:
            text = dry_run_text(f"audio-stems-create:{mode}", f"Stems ({mode})", client)
            return {"ui": {"text": [text]}, "result": (skip_output(), skip_output(), text)}
        args = {"id": cid, "mode": mode}
        args["idempotency_key"] = idempotency_key({"tool": "audio-stems-create", **args}, run_number)
        print(f"[Suno] Stems: splitting {cid} ({mode})")
        try:
            group = client.call_tool("audio-stems-create", args)
        except MCPError as exc:
            raise SunoError(str(exc)) from None
        group_id = str(group.get("group_id") or group.get("id") or "")
        if not group_id or group_id == cid:
            raise SunoError(f"Suno gave no stem group id: {json.dumps(group)[:300]}")
        print(f"[Suno] Stems: group {group_id}" + (" (replayed, no new charge)"
                                                  if group.get("idempotency_replayed") else ""))
        deadline = time.monotonic() + max_wait_seconds
        while str(group.get("status") or "pending").lower() not in STEM_DONE:
            if time.monotonic() >= deadline:
                raise SunoError(f"Stems not ready after {max_wait_seconds} s. Run again (same run_number) "
                                "to keep waiting without paying again.")
            sleep(5)
            try:
                group = client.call_tool("audio-stems-retrieve", {"id": cid, "group_id": group_id})
            except MCPError as exc:  # transient errors were already retried by the client
                raise SunoError(f"{exc}\nThe split is paid for: run again (same run_number) to keep "
                                "waiting without paying again.") from None
        stems = stems_from_group(group)
        status = str(group.get("status", "")).lower()
        if status in ("error", "failed") or not any(stem_id(s) and not stem_failed(s) for s in stems):
            raise SunoError(f"Stem split failed: {json.dumps(group)[:300]}")
        lines = [f"Stem group {group_id}: {status}"]
        lines += [f"take {s.get('take', '?')} {stem_part(s) or '?'}: {stem_id(s)}"
                  + (" (failed)" if stem_failed(s) else "") for s in stems]
        summary = "\n".join(lines)
        print(f"[Suno] Stems: {len(stems)} stems ({status})")
        return {"ui": {"text": [summary]},
                "result": (json.dumps(group, indent=2, ensure_ascii=False),
                           ",".join(stem_id(s) for s in stems if not stem_failed(s)), summary)}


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
        if not isinstance(group, dict):
            raise SunoError("stems_json must come from Suno Stems.")
        stems = stems_from_group(group)
        stem = find_stem(stems, part, take)
        if not stem:
            have = sorted({stem_part(s) or "?" for s in stems})
            raise SunoError(f"No '{part}' stem in this split. It has: {', '.join(have) or 'nothing'}.")
        if stem_failed(stem):
            raise SunoError(f"The '{part}' stem (take {take}) failed on Suno; try the other take.")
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
