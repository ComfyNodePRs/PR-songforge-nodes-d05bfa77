"""More ways to make audio: Sounds, Speech, Mashup, Remix (reference songs), MIDI and MIDI upload.

Paid nodes follow the same rules as Generate: a stable idempotency key from the inputs and a
fixed `run_number`, and `dry_run` to see the estimated price first.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

import requests

from .generate import (CATEGORY, CUSTOM_MODEL_INPUT, DRY_RUN, DURATION_GUIDANCE, DURATION_STRICT, MAX_MODE,
                       RUN_NUMBER_FIXED, SunoError, add_duration_options, add_identity, create_songs, dry_run_text, fetch_bytes, pick_id, skip_output,
                       split_ids)
from . import generate as _g
from .library import resolve_input_path
from .mcp_client import MCPError
from .remix import SONG_INPUT, VARIETY, _common_args, _optional_shared, wait_source

MAKE_CATEGORY = f"{CATEGORY}/create"
KEYS = ["auto", "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B",
        "Cm", "C#m", "Dm", "D#m", "Em", "Fm", "F#m", "Gm", "G#m", "Am", "A#m", "Bm"]
RESULT_TYPES = ("STRING", "STRING", "STRING", "STRING")
RESULT_NAMES = ("clip_ids", "clip_id_1", "clip_id_2", "raw_json")


class SunoSounds:
    """Short sound effects, one-shots or loops. About 1 credit per sound (2 per run)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "description": ("STRING", {"multiline": True, "default": "boom bap drum loop, dusty vinyl"}),
                "loop": ("BOOLEAN", {"default": False, "tooltip": "A seamless loop instead of a one-shot."}),
                "tempo": ("INT", {"default": 0, "min": 0, "max": 300, "tooltip": "BPM. 0 = let Suno choose."}),
                "key": (KEYS, {"default": "auto"}),
                "run_number": RUN_NUMBER_FIXED,
            },
            "optional": {"title": ("STRING", {"default": ""}), "dry_run": DRY_RUN},
        }

    RETURN_TYPES = RESULT_TYPES
    RETURN_NAMES = RESULT_NAMES
    FUNCTION = "run"
    CATEGORY = MAKE_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Makes 2 short sounds (effects, one-shots or loops) from a description, like suno.com's "
                   "Sounds. About 1 credit each. Needs a Pro plan or higher.")

    def run(self, description: str, loop: bool, tempo: int, key: str, run_number: int, title: str = "",
            dry_run: bool = False):
        description = description.strip()
        if not description:
            raise SunoError("Describe the sound.")
        args: dict[str, Any] = {"description": description[:500]}
        if loop:
            args["loop"] = True
        if tempo:
            args["tempo"] = int(tempo)
        if key != "auto":
            args["key"] = key
        if title.strip():
            args["title"] = title.strip()[:256]
        return create_songs(args, run_number, label="Sounds", tool="sounds-create", dry_run=dry_run)


class SunoSpeech:
    """Spoken word: your script read verbatim, or words Suno writes from a prompt."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "mode": (["script (read my words)", "prompt (Suno writes the words)"], {"default": "script (read my words)"}),
                "text": ("STRING", {"multiline": True, "default": "Welcome to the show. Tonight: three new songs."}),
                "run_number": RUN_NUMBER_FIXED,
            },
            "optional": {
                "style": ("STRING", {"default": "", "tooltip": "Delivery, e.g. 'calm narrator, warm'. Script mode only."}),
                "backing_music": ("BOOLEAN", {"default": False}),
                "vocal_gender": (["auto", "male", "female"], {"default": "auto"}),
                "voice_id": ("STRING", {"default": "", "tooltip": "One of your suno.com voices (Suno Voice node)."}),
                "title": ("STRING", {"default": ""}),
                "duration_seconds": ("INT", {"default": 0, "min": 0, "max": 360, "tooltip": "0 = let Suno choose."}),
                "duration_strict": DURATION_STRICT,
                "duration_guidance": DURATION_GUIDANCE,
                "workspace_id": ("STRING", {"default": ""}),
                "dry_run": DRY_RUN,
            },
        }

    RETURN_TYPES = RESULT_TYPES
    RETURN_NAMES = RESULT_NAMES
    FUNCTION = "run"
    CATEGORY = MAKE_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = "Makes spoken-word audio (Suno Speech). Spends credits. Needs the speech feature on your plan."

    def run(self, mode: str, text: str, run_number: int, style: str = "", backing_music: bool = False,
            vocal_gender: str = "auto", voice_id: str = "", title: str = "", duration_seconds: int = 0,
            duration_strict: str = "auto", duration_guidance: str = "auto", workspace_id: str = "",
            dry_run: bool = False):
        text = text.strip()
        if not text:
            raise SunoError("Write the script or the prompt.")
        args: dict[str, Any] = {}
        if mode.startswith("script"):
            args["script"] = text[:5000]
            if style.strip():
                args["style"] = style.strip()[:1000]
        else:
            if style.strip():
                raise SunoError("Style only works with a script. Clear it, or switch mode to script.")
            args["prompt"] = text[:2887 if backing_music else 2947]
        if backing_music:
            args["backing_music"] = True
        if vocal_gender in ("male", "female"):
            args["vocal_gender"] = vocal_gender
        if voice_id.strip():
            args["voice_id"] = voice_id.strip()
        if title.strip():
            args["title"] = title.strip()[:256]
        if duration_seconds:
            if not 15 <= duration_seconds <= 360:
                raise SunoError("duration_seconds must be 0 (auto) or 15-360.")
            args["duration"] = int(duration_seconds)
        add_duration_options(args, duration_strict, duration_guidance)
        if workspace_id.strip():
            args["workspace_id"] = workspace_id.strip()
        return create_songs(args, run_number, label="Speech", tool="speech-create", dry_run=dry_run)


class SunoMashup:
    """Blend two finished songs into new ones. Spends credits (2 songs per run)."""

    @classmethod
    def INPUT_TYPES(cls):
        opt = _optional_shared()
        opt["audio_influence"] = ("FLOAT", {"default": -1.0, "min": -1.0, "max": 1.0, "step": 0.05,
                                           "tooltip": "-1 = default. 0-1: reinterpret freely to stay near "
                                                      "the two originals."})
        return {
            "required": {
                "clip_id": ("STRING", {"forceInput": True}),
                "song": SONG_INPUT,
                "other_clip_id": ("STRING", {"forceInput": True}),
                "other_song": SONG_INPUT,
                "run_number": RUN_NUMBER_FIXED,
            },
            "optional": {**opt, "variety": VARIETY, "dry_run": DRY_RUN, "max_mode": MAX_MODE,
                         "custom_model_id": CUSTOM_MODEL_INPUT},
        }

    RETURN_TYPES = RESULT_TYPES
    RETURN_NAMES = RESULT_NAMES
    FUNCTION = "run"
    CATEGORY = f"{CATEGORY}/edit"
    OUTPUT_NODE = True
    DESCRIPTION = "Mashes two finished songs together (Suno Mashup). Spends credits: 2 songs per run."

    def run(self, clip_id: str, song: int, other_clip_id: str, other_song: int, run_number: int,
            dry_run: bool = False, max_mode: bool = False, custom_model_id: str = "", **kw):
        a, b = pick_id(clip_id, song), pick_id(other_clip_id, other_song)
        if a == b:
            raise SunoError("Pick two different songs.")
        wait_source(a)
        wait_source(b)
        args: dict[str, Any] = {"id": a, "additional_audio_id": b}
        _common_args(args, **kw)
        add_identity(args, "", custom_model_id, max_mode)
        return create_songs(args, run_number, label="Mashup", tool="audio-mashups-create", dry_run=dry_run)


class SunoRemix:
    """Work from up to 10 of your songs with an instruction: remaster, restyle, change words,
    redo or cut a section, sample. Spends credits (2 songs per run)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "clip_ids": ("STRING", {"forceInput": True,
                             "tooltip": "1-10 source songs (comma separated), e.g. from Library or Generate."}),
                "instruction": ("STRING", {"multiline": True,
                                "default": "Change the second line of the chorus to 'we never sleep tonight'",
                                "tooltip": "What to do: remaster, restyle as..., change these words..., redo "
                                           "0:45-1:10 with..., add a bridge, drop the drums, sample the intro..."}),
                "run_number": RUN_NUMBER_FIXED,
            },
            "optional": {
                "use_songs": ("STRING", {"default": "", "tooltip": "Which of the incoming ids to use, e.g. '1' or "
                                                                   "'1,3'. Empty = all (max 10)."}),
                "model": ("STRING", {"default": "", "tooltip": "Leave empty for your plan's default model."}),
                "title": ("STRING", {"default": ""}),
                "instrumental": ("BOOLEAN", {"default": False}),
                "workspace_id": ("STRING", {"default": ""}),
                "dry_run": DRY_RUN,
            },
        }

    RETURN_TYPES = RESULT_TYPES
    RETURN_NAMES = RESULT_NAMES
    FUNCTION = "run"
    CATEGORY = f"{CATEGORY}/edit"
    OUTPUT_NODE = True
    DESCRIPTION = ("Makes new songs from your existing ones plus an instruction, like suno.com's Replace Section "
                   "and remix tools: change sung words, redo a time range, add or cut a section, remaster, "
                   "restyle or sample. Spends credits: 2 songs per run.")

    def run(self, clip_ids: str, instruction: str, run_number: int, use_songs: str = "", model: str = "",
            title: str = "", instrumental: bool = False, workspace_id: str = "", dry_run: bool = False):
        ids = split_ids(clip_ids)
        if use_songs.strip():
            try:
                picks = [int(p) for p in split_ids(use_songs)]
            except ValueError:
                raise SunoError("use_songs takes numbers, e.g. '1' or '1,3'.") from None
            ids = [ids[p - 1] for p in picks if 1 <= p <= len(ids)]
        ids = list(dict.fromkeys(ids))
        if not ids:
            raise SunoError("No source songs.")
        if len(ids) > 10:
            raise SunoError("Suno takes at most 10 source songs.")
        if not instruction.strip():
            raise SunoError("Write what Suno should do with the songs.")
        for cid in ids:
            wait_source(cid)
        args: dict[str, Any] = {"description": instruction.strip()[:3000], "reference_audio_ids": ids,
                                "instrumental": bool(instrumental)}
        if model.strip():
            args["model"] = model.strip()
        if title.strip():
            args["title"] = title.strip()[:256]
        if workspace_id.strip():
            args["workspace_id"] = workspace_id.strip()
        return create_songs(args, run_number, label="Remix", tool="audio-create", dry_run=dry_run)


# -------------------------------------------------------------------- MIDI

def _output_folder() -> Path:
    try:
        import folder_paths  # type: ignore
        return Path(folder_paths.get_output_directory()) / "suno"
    except Exception:
        return Path("output") / "suno"


class SunoMIDI:
    """Transcribe a song (or a stem) to a multi-track .mid file. 10 credits; free for Get Stems stems
    and for songs already transcribed. Needs a Premier plan."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "clip_id": ("STRING", {"forceInput": True}),
                "song": SONG_INPUT,
                "max_wait_seconds": ("INT", {"default": 300, "min": 30, "max": 1800}),
            },
            "optional": {"dry_run": DRY_RUN},
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("midi_path", "instruments", "raw_json")
    FUNCTION = "run"
    CATEGORY = MAKE_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Turns a finished song or stem into a multi-track MIDI file (like suno.com Studio) and saves "
                   "it to output/suno. 10 credits, charged once; stems from Suno Stems and songs already "
                   "transcribed are free. Needs a Premier plan.")

    def run(self, clip_id: str, song: int, max_wait_seconds: int, dry_run: bool = False):
        cid = pick_id(clip_id, song)
        client = _g.shared_client()
        wait_source(cid, client)
        if dry_run:
            text = dry_run_text("audio-midi", "MIDI", client)
            return {"ui": {"text": [text]}, "result": (skip_output(), skip_output(), text)}
        deadline = time.monotonic() + max_wait_seconds
        print(f"[Suno] MIDI: transcribing {cid}")
        while True:
            try:
                res = client.call_tool("audio-midi", {"id": cid})
            except MCPError as exc:
                raise SunoError(str(exc)) from None
            status = str(res.get("status", "")).lower()
            if status in ("ok", "complete") or res.get("url"):
                break
            if status in ("failed", "error"):
                raise SunoError("Suno's MIDI transcription failed; nothing was charged.")
            if time.monotonic() >= deadline:
                raise SunoError(f"MIDI not ready after {max_wait_seconds} s. Run again; it is charged only once.")
            time.sleep(5)
        url = str(res.get("url") or "")
        if not url:
            raise SunoError(f"Suno gave no MIDI link: {json.dumps(res)[:300]}")
        folder = _output_folder()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{cid[:8]}.mid"
        path.write_bytes(fetch_bytes(url))
        inst = res.get("instruments") or []
        names = ", ".join(f"{i.get('name') or i.get('instrument') or '?'} ({i.get('notes', i.get('note_count', '?'))})"
                          if isinstance(i, dict) else str(i) for i in inst)
        text = f"Saved {path}" + (f"\nTracks: {names}" if names else "")
        return {"ui": {"text": [text]}, "result": (str(path), names, json.dumps(res, indent=2, ensure_ascii=False))}


def post_multipart(url: str, fields: dict[str, Any], data: bytes, filename: str, http=None) -> None:
    if not url.startswith("https://"):
        raise SunoError("Suno gave a non-HTTPS upload address; not sending the file.")
    files = [(str(k), (None, str(v))) for k, v in (fields or {}).items()]
    files.append(("file", (filename, data, "audio/midi")))
    try:
        res = (http or requests).post(url, files=files, timeout=(10, 120))
    except requests.RequestException as exc:
        raise SunoError(f"MIDI upload failed ({type(exc).__name__}). Run the node again.") from None
    if not 200 <= res.status_code < 300:
        raise SunoError(f"Suno's storage refused the MIDI file (HTTP {res.status_code}).")


_midi_cache: dict[str, str] = {}


class SunoMIDIUpload:
    """Upload a .mid score for Suno Generate (Simple) to play. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"midi_path": ("STRING", {"default": "",
                             "tooltip": "A .mid/.midi file (under 256 KB), e.g. from Mozart MIDI or Suno MIDI. "
                                        "Relative paths are looked up in ComfyUI's input folder."})}}

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("midi_upload_id",)
    FUNCTION = "run"
    CATEGORY = MAKE_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Uploads a MIDI score so Suno Generate (Simple) can write a song that plays it (model v6-wild). "
                   "Free.")

    def run(self, midi_path: str, http=None):
        path = resolve_input_path(midi_path)
        if path.suffix.lower() not in (".mid", ".midi"):
            raise SunoError("Choose a .mid or .midi file.")
        data = path.read_bytes()
        if len(data) > 256 * 1024:
            raise SunoError("Suno takes MIDI files up to 256 KB.")
        digest = hashlib.sha256(data).hexdigest()
        if digest in _midi_cache:
            mid = _midi_cache[digest]
            return {"ui": {"text": [f"Already uploaded: {mid}"]}, "result": (mid,)}
        client = _g.shared_client()
        try:
            created = client.call_tool("midi-upload-create", {})
            mid = str(created.get("midi_upload_id") or created.get("id") or "")
            if not mid or not created.get("upload_url"):
                raise SunoError(f"Suno's MIDI upload reply had no address: {json.dumps(created)[:300]}")
            post_multipart(str(created["upload_url"]), created.get("upload_fields") or {}, data, path.name, http)
            done = client.call_tool("midi-upload-complete", {"id": mid})
        except MCPError as exc:
            raise SunoError(str(exc)) from None
        mid = str(done.get("midi_upload_id") or mid)
        _midi_cache[digest] = mid
        return {"ui": {"text": [f"MIDI uploaded: {mid}"]}, "result": (mid,)}


NODE_CLASS_MAPPINGS = {
    "SunoSounds": SunoSounds,
    "SunoSpeech": SunoSpeech,
    "SunoMashup": SunoMashup,
    "SunoRemix": SunoRemix,
    "SunoMIDI": SunoMIDI,
    "SunoMIDIUpload": SunoMIDIUpload,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "SunoSounds": "Suno Sounds",
    "SunoSpeech": "Suno Speech",
    "SunoMashup": "Suno Mashup",
    "SunoRemix": "Suno Remix / Replace Section",
    "SunoMIDI": "Suno MIDI",
    "SunoMIDIUpload": "Suno MIDI Upload",
}
