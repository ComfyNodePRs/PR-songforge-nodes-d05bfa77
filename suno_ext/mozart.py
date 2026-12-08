"""MozartAI backend nodes (REST API, model hans-2).

Mozart runs beside the Suno nodes as its own set of nodes (category "Mozart"):
the two services take different inputs (a prompt instead of style + exclude,
section rewrite instead of extend, stems as direct files) and use different
sign-in (API key instead of OAuth), so one node per service reads clearer
than a backend switch that hides half the widgets.

Credit safety is the same as for Suno: every spending node sends an
idempotency key built from its inputs + ``run_number``. Running it again with
the same inputs returns the first job and charges nothing. ``dry_run`` prices
a request without starting it.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .generate import RUN_NUMBER_FIXED, RUN_NUMBER_INPUT, decode_audio, fetch_bytes, save_to_output, split_ids
from .mozart_client import MozartClient, MozartError, idempotency_key, key_source, mask, remove_key, save_key
from .mozart_client import api_key as current_key

CATEGORY = "Mozart"
EDIT_CATEGORY = f"{CATEGORY}/edit"
SUBFOLDER = "mozart"

SONG_INPUT = ("INT", {"default": 1, "min": 1, "max": 24,
                      "tooltip": "Which song when several ids come in (Mozart makes 2 per run)."})
DRY_RUN = ("BOOLEAN", {"default": False,
                       "tooltip": "On = only show the price and your balance. Nothing is created or charged."})
SLIDER = ("FLOAT", {"default": -1.0, "min": -1.0, "max": 1.0, "step": 0.05,
                    "tooltip": "-1 = let the model decide. 0-1 otherwise."})
WAIT_INPUT = ("INT", {"default": 600, "min": 30, "max": 1800})
PROJECT_INPUT = ("STRING", {"default": "", "tooltip": "Optional Mozart project id. Empty = the key's current "
                                                     "project. A project holds 100 songs."})


def max_credits_input(default: int = 0):
    return ("INT", {"default": default, "min": 0, "max": 100000,
                    "tooltip": "Spend guard. Above 0, the price is checked first (free) and the node stops "
                               "without spending if it costs more than this. 0 = no check."})

HAS_KEY = ("BOOLEAN", {"forceInput": True,
                        "tooltip": "Connect from Mozart API Key so the key is saved before this node runs."})

JOB_TYPES = ("STRING", "STRING", "STRING", "STRING", "STRING")
JOB_NAMES = ("song_ids", "song_id_1", "song_id_2", "job_id", "raw_json")


def client() -> MozartClient:
    """One place to build the client, so tests can swap it."""
    return MozartClient()


UPLOAD_PREFIX = "upload:"


def _pick(song_ids: str, song: int, uploads: bool = False) -> str:
    """One id from a comma list. Mozart Upload outputs 'upload:<id>'; only nodes that can use an
    uploaded file accept it (uploads=True)."""
    ids = split_ids(song_ids)
    if not ids:
        raise MozartError("No Mozart song id given. (Was the generating node a dry run?)")
    sid = ids[min(max(int(song), 1), len(ids)) - 1]
    if sid.startswith(UPLOAD_PREFIX) and not uploads:
        raise MozartError("This node needs a song from your Mozart library, not an uploaded file. "
                          "Uploads work with Mozart Cover, Edit Section and MIDI.")
    return sid


def upload_id_of(sid: str) -> str:
    """'upload:<id>' -> '<id>', or '' for a library song id."""
    return sid[len(UPLOAD_PREFIX):] if sid.startswith(UPLOAD_PREFIX) else ""


def wait_upload(c: MozartClient, upload_id: str, max_wait_s: int = 600, just_sent: bool = False) -> dict[str, Any]:
    """Poll GET /uploads/{id} (free) until the file is ready."""
    import time as _time

    from .mozart_client import check_interrupted
    deadline = _time.monotonic() + max_wait_s
    while True:
        check_interrupted()
        up = c.get(f"uploads/{upload_id}")
        status = str(up.get("status") or "")
        if status == "ready":
            return up
        if status == "failed":
            raise MozartError(f"Mozart could not process upload {upload_id}.")
        if status == "awaiting_file" and not just_sent:
            raise MozartError(f"Upload {upload_id} has no file yet. Run Mozart Upload again.")
        if _time.monotonic() >= deadline:
            raise MozartError(f"Upload {upload_id} still {status or 'processing'} after {max_wait_s} s.")
        c.sleep(3)


def _clean(text: str) -> str:
    return (text or "").strip()


def _check_len(name: str, value: str, limit: int) -> None:
    if len(value) > limit:
        raise MozartError(f"{name} is {len(value)} characters; Mozart accepts at most {limit}.")


def _summary_estimate(est: dict[str, Any] | None) -> str:
    est = est or {}
    return (f"Dry run: costs {est.get('credits_required', '?')} credits. "
            f"Balance {est.get('balance', '?')} -> {est.get('balance_after', '?')}. Nothing was started.")


def model_max_duration(model: str, c: MozartClient | None = None) -> float | None:
    """The model's max_duration_seconds from GET /models (free). None = the model picks its own
    length and refuses duration_seconds (GENERATION_INPUT_NOT_SUPPORTED_BY_MODEL)."""
    try:
        res = (c or client()).get("models")
    except MozartError:
        return None
    items = res.get("data") or res.get("models") or (res if isinstance(res, list) else [])
    for m in items if isinstance(items, list) else []:
        if isinstance(m, dict) and m.get("id") == model:
            v = m.get("max_duration_seconds")
            return float(v) if isinstance(v, (int, float)) and v > 0 else None
    return None


def _skip():
    """Output for a dry run: ComfyUI's ExecutionBlocker(None) quietly skips every node fed by it,
    so a dry run ends without errors. Outside ComfyUI (tests) it is an empty string."""
    try:
        from comfy_execution.graph import ExecutionBlocker  # type: ignore
        return ExecutionBlocker(None)
    except Exception:
        return ""


def check_price(c: MozartClient, path: str, body: dict[str, Any], max_credits: int, label: str) -> None:
    """Spend guard: price the request with a free dry run and refuse it above max_credits
    (or above the balance). Does nothing when max_credits is 0."""
    if not max_credits or body.get("dry_run"):
        return
    res = c.post(path, {**body, "dry_run": True}, idem="dry-" + uuid.uuid4().hex)
    est = res.get("estimate") or {}
    need, bal = est.get("credits_required"), est.get("balance")
    if isinstance(need, (int, float)) and need > max_credits:
        raise MozartError(f"{label} would cost {need:g} credits, more than max_credits ({max_credits}). "
                          "Nothing was started. Raise max_credits to allow it.")
    if isinstance(need, (int, float)) and isinstance(bal, (int, float)) and need > bal:
        raise MozartError(f"{label} costs {need:g} credits but your balance is {bal:g}. Nothing was started.")
    print(f"[Mozart] {label}: price {need} credits (max_credits {max_credits}), balance {bal}")


def post_job(c: MozartClient, path: str, body: dict[str, Any], run_number: int, label: str) -> dict[str, Any]:
    """POST a paid job with its stable idempotency key. A full project (100 songs) is retried
    once without project_id, which Mozart's docs recommend; the first try charged nothing."""
    try:
        return c.post(path, body, idem=idempotency_key(path, body, run_number))
    except MozartError as exc:
        if exc.code != "PUBLIC_API_PROJECT_SONG_LIMIT_REACHED" or "project_id" not in body:
            raise
        body = {k: v for k, v in body.items() if k != "project_id"}
        print(f"[Mozart] {label}: project is full, starting in a new project instead")
        return c.post(path, body, idem=idempotency_key(path, body, run_number))


def start_job(path: str, body: dict[str, Any], run_number: int, label: str,
              c: MozartClient | None = None, max_credits: int = 0) -> dict[str, Any]:
    """POST a job with a stable idempotency key; return ComfyUI's ui/result dict."""
    c = c or client()
    body = {k: v for k, v in body.items() if v is not None}
    if body.get("dry_run"):
        res = c.post(path, body, idem="dry-" + uuid.uuid4().hex)
        text = _summary_estimate(res.get("estimate"))
        print(f"[Mozart] {label}: {text}")
        text += " Nodes after this one are skipped."
        return {"ui": {"text": [text]},
                "result": (_skip(), _skip(), _skip(), _skip(), json.dumps(res, indent=2, ensure_ascii=False))}
    check_price(c, path, body, max_credits, label)
    print(f"[Mozart] {label}: starting job (run_number {run_number})")
    res = post_job(c, path, body, run_number, label)
    job = res.get("job") or {}
    job_id = str(job.get("id") or "")
    if not job_id:
        raise MozartError(f"Mozart started no job: {json.dumps(res)[:300]}")
    ids = [str(i) for i in job.get("song_ids") or []]
    print(f"[Mozart] {label}: job {job_id} ({job.get('status')}), songs {ids}")
    text = f"{label}: job {job_id} {job.get('status', '')}" + (f", songs {', '.join(ids)}" if ids else "")
    return {"ui": {"text": [text]},
            "result": (",".join(ids), ids[0] if ids else "", ids[1] if len(ids) > 1 else "", job_id,
                       json.dumps(res, indent=2, ensure_ascii=False))}


# ------------------------------------------------------------- key / account

class MozartApiKey:
    """Save, check or remove your Mozart API key (kept in ComfyUI's user folder, not in the workflow)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "action": (["save pasted key", "remove saved key"], {"default": "save pasted key",
                    "tooltip": "'save pasted key' saves a key pasted below (or just shows the status "
                               "when the box is empty). 'remove saved key' deletes it."}),
            },
            "optional": {
                "api_key": ("STRING", {"default": "",
                    "tooltip": "Paste a key from mozartai.com/developers/account and run the workflow. "
                               "It is saved to user/suno/mozart.json and this box is cleared, so the "
                               "key doesn't stay in the workflow."}),
            },
        }

    RETURN_TYPES = ("BOOLEAN", "STRING")
    RETURN_NAMES = ("has_key", "status")
    FUNCTION = "run"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Stores the Mozart API key used by every Mozart node. Connect has_key to the Mozart "
                   "nodes so this runs first. MOZART_API_KEY (environment) wins if set.")

    @classmethod
    def IS_CHANGED(cls, **_):
        return float("nan")

    def run(self, action: str = "save pasted key", api_key: str = ""):
        key_in = _clean(api_key)
        text = ""
        if action.startswith("remove"):
            text = "Removed the saved Mozart API key." if remove_key() else "No saved Mozart API key to remove."
        elif key_in:
            save_key(key_in)
            text = f"Saved Mozart API key {mask(key_in)}."
        current = current_key()
        status = (f"Mozart API key {mask(current)} from {key_source()}." if current
                  else "No Mozart API key. Paste one into api_key and run again.")
        text = (text + "\n" + status).strip()
        # Tells web/mozart_key.js to empty the api_key box, so the key isn't saved in the workflow.
        return {"ui": {"text": [text], "clear_api_key": [bool(key_in)]}, "result": (bool(current), text)}


def summarize_account(me: dict[str, Any], credits: dict[str, Any]) -> str:
    lines = []
    user = me.get("user") if isinstance(me.get("user"), dict) else {}
    name = user.get("email") or user.get("name") or me.get("email") or me.get("name")
    lines.append(f"Account: {name or 'connected'}")
    plan = me.get("plan")
    if isinstance(plan, dict):
        plan = plan.get("name") or plan.get("id")
    if plan:
        lines.append(f"Plan: {plan}")
    if me.get("test_mode") or me.get("livemode") is False:
        lines.append("Test mode: on (sample results, no real songs)")
    if "error" in credits:
        lines.append(f"Credits: {credits['error']}")
    else:
        lines.append(f"Credits available: {credits.get('available', credits.get('balance', 'unknown'))}")
        if credits.get("key_daily_limit") is not None:
            lines.append(f"Key spent today: {credits.get('key_spent_today', 0)} of {credits['key_daily_limit']}")
        ops = credits.get("operation_credits") or []
        if ops:
            lines.append("Costs: " + ", ".join(f"{o.get('operation')} {o.get('credits')}/{o.get('per')}"
                                               for o in ops if isinstance(o, dict)))
    return "\n".join(lines)


class MozartAccount:
    """Show the Mozart account, plan and credits. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {"refresh": ("INT", {"default": 0, "min": 0, "max": 2**31 - 1,
                                              "tooltip": "Change to fetch again."})},
            "optional": {"has_key": ("BOOLEAN", {"forceInput": True,
                         "tooltip": "Connect from Mozart API Key so this runs after the key is saved."})},
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("summary", "raw_json")
    FUNCTION = "run"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = "Reads your Mozart account and credit balance. Spends no credits."

    def run(self, refresh: int, has_key: bool | None = None):
        c = client()
        me = c.get("me")
        try:
            credits = c.get("credits")
        except MozartError as exc:
            credits = {"error": str(exc)}
        summary = summarize_account(me, credits)
        raw = json.dumps({"me": me, "credits": credits}, indent=2, ensure_ascii=False)
        return {"ui": {"text": [summary]}, "result": (summary, raw)}


# ------------------------------------------------------------------ generate

class MozartGenerate:
    """Make two songs from a prompt (and optional lyrics) with Hans 2. Spends credits (25 per run)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "prompt": ("STRING", {"multiline": True,
                                      "default": "An upbeat synthwave song about driving at night",
                                      "tooltip": "Style, mood, instruments, topic. Connect a Suno Style Builder "
                                                 "or Genre Recipe 'style' here if you like."}),
                "instrumental": ("BOOLEAN", {"default": False}),
                "run_number": RUN_NUMBER_INPUT,
            },
            "optional": {
                "lyrics": ("STRING", {"multiline": True, "default": "",
                                      "tooltip": "Empty = Mozart writes them. [Verse]/[Chorus] labels work. "
                                                 "Not allowed with instrumental."}),
                "title": ("STRING", {"default": ""}),
                "duration_seconds": ("INT", {"default": 0, "min": 0, "max": 300,
                                             "tooltip": "0 = let Mozart choose. Only used by models that take a "
                                                        "length; hans-2 picks its own and this is ignored. "
                                                        "Cost is per request, not per second."}),
                "model": (["hans-2"], {"default": "hans-2"}),
                "project_id": PROJECT_INPUT,
                "dry_run": DRY_RUN,
                "has_key": HAS_KEY,
                "max_credits": max_credits_input(0),
            },
        }

    RETURN_TYPES = JOB_TYPES
    RETURN_NAMES = JOB_NAMES
    FUNCTION = "run"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Creates 2 songs with Mozart Hans 2 (25 credits). Same inputs + same run_number "
                   "returns the same job without a new charge.")

    def run(self, prompt: str, instrumental: bool, run_number: int, lyrics: str = "", title: str = "",
            duration_seconds: int = 0, model: str = "hans-2", project_id: str = "", dry_run: bool = False,
            has_key: bool | None = None, max_credits: int = 0):
        prompt, lyrics, title = _clean(prompt), _clean(lyrics), _clean(title)
        if not prompt:
            raise MozartError("Write a prompt.")
        if lyrics and instrumental:
            raise MozartError("Lyrics and instrumental can't be combined. Clear one of them.")
        _check_len("Prompt", prompt, 10000)
        _check_len("Lyrics", lyrics, 3000)
        body: dict[str, Any] = {"prompt": prompt, "model": model or "hans-2"}
        if instrumental:
            body["instrumental"] = True
        if lyrics:
            body["lyrics"] = lyrics
        if title:
            body["title"] = title[:200]
        note = ""
        if duration_seconds:
            limit = model_max_duration(body["model"])
            if limit:
                body["duration_seconds"] = min(int(duration_seconds), int(limit))
            else:
                note = f"Note: {body['model']} picks its own length, so duration_seconds was not sent."
                print(f"[Mozart] Generate: {note}")
        if _clean(project_id):
            body["project_id"] = _clean(project_id)
        if dry_run:
            body["dry_run"] = True
        out = start_job("songs", body, run_number, "Generate", max_credits=max_credits)
        if note:
            out["ui"]["text"] = [out["ui"]["text"][0] + "\n" + note]
        return out


LOOP_INSTRUMENTS = ["drums", "bass", "keys", "guitar", "synth", "strings", "pad", "vocal_chops", "other"]
LOOP_KEYS = ["C", "C#", "Db", "D", "D#", "Eb", "E", "F", "F#", "Gb", "G", "G#", "Ab", "A", "A#", "Bb", "B"]


def loop_seconds(bars: int, bpm: int) -> float:
    """Length of a 4/4 loop: bars x 4 beats x 60 / bpm."""
    return int(bars) * 4 * 60 / int(bpm)


class MozartInstrumentLoop:
    """Make a solo instrument loop in a key and tempo, cut on the bar (mozart-stem-1).
    Spends credits: 33 per started minute of loop (8 bars at 120 BPM = 16 s = 33)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "instrument": (LOOP_INSTRUMENTS, {"default": "drums"}),
                "bars": (["8", "16", "32", "64"], {"default": "8", "tooltip": "Bars of 4/4."}),
                "bpm": ("INT", {"default": 120, "min": 60, "max": 200}),
                "key": (LOOP_KEYS, {"default": "C"}),
                "key_mode": (["major", "minor"], {"default": "minor"}),
                "run_number": RUN_NUMBER_INPUT,
            },
            "optional": {
                "prompt": ("STRING", {"multiline": True, "default": "",
                                      "tooltip": "Genre, mood, playing and sound. Max 1000 characters."}),
                "title": ("STRING", {"default": ""}),
                "dry_run": DRY_RUN,
                "has_key": HAS_KEY,
                "max_credits": max_credits_input(66),
                "project_id": PROJECT_INPUT,
            },
        }

    RETURN_TYPES = JOB_TYPES
    RETURN_NAMES = JOB_NAMES
    FUNCTION = "run"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Makes 2 loops of one instrument in your key and tempo, cut exactly on the bar so they "
                   "repeat cleanly. Load them with Mozart Load Audio.")

    def run(self, instrument: str, bars: str, bpm: int, key: str, key_mode: str, run_number: int,
            prompt: str = "", title: str = "", dry_run: bool = False, has_key: bool | None = None,
            max_credits: int = 66, project_id: str = ""):
        prompt = _clean(prompt)
        _check_len("Prompt", prompt, 1000)
        body: dict[str, Any] = {"instrument": instrument, "bars": int(bars), "bpm": int(bpm), "key": key,
                                "key_mode": key_mode, "model": "mozart-stem-1"}
        if prompt:
            body["prompt"] = prompt
        if _clean(title):
            body["title"] = _clean(title)[:200]
        if _clean(project_id):
            body["project_id"] = _clean(project_id)
        if dry_run:
            body["dry_run"] = True
        out = start_job("stems", body, run_number, "Instrument Loop", max_credits=max_credits)
        secs = loop_seconds(int(bars), int(bpm))
        out["ui"]["text"] = [out["ui"]["text"][0] + f"\nLoop length: {secs:g} s ({bars} bars at {bpm} BPM)."]
        return out


class MozartWait:
    """Wait until a Mozart job has finished. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"job_id": ("STRING", {"forceInput": True}),
                             "until": (["complete", "playable"], {"default": "complete"}),
                             "max_wait_seconds": WAIT_INPUT}}

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("song_ids", "summary", "job_json")
    FUNCTION = "run"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True

    def run(self, job_id: str, until: str, max_wait_seconds: int):
        ids = split_ids(job_id)
        if not ids:
            raise MozartError("No job id given. (Was the generating node a dry run?)")
        jobs = client().wait_jobs(ids, until, max_wait_seconds)  # 20 per call, in batches
        lines, songs = [], []
        for j in jobs:
            songs += [str(s) for s in j.get("song_ids") or []]
            err = j.get("error") or {}
            lines.append(f"{j.get('kind', 'job')} {j.get('id')}: {j.get('status')}"
                         + (f", {j['credits_charged']} credits" if j.get("credits_charged") is not None else "")
                         + (f" - {err.get('message')}" if err else ""))
        summary = "\n".join(lines)
        return {"ui": {"text": [summary]},
                "result": (",".join(songs), summary, json.dumps(jobs, indent=2, ensure_ascii=False))}


class MozartLoadAudio:
    """Load a finished Mozart song as ComfyUI AUDIO. Downloads are free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "song_id": ("STRING", {"forceInput": True,
                    "tooltip": "One id, or song_ids from Mozart Generate (then 'song' picks which)."}),
                "format": (["mp3", "wav", "flac", "m4a"], {"default": "mp3",
                           "tooltip": "mp3 or wav (44.1 kHz, 16-bit) work for every song. Mozart serves flac "
                                      "and m4a only for mastered songs; otherwise wav is used instead."}),
            },
            "optional": {
                "song": SONG_INPUT,
                "save_file": ("BOOLEAN", {"default": True,
                              "tooltip": "Save to output/mozart and show a player on this node."}),
                "max_wait_seconds": WAIT_INPUT,
            },
        }

    RETURN_TYPES = ("AUDIO", "STRING")
    RETURN_NAMES = ("audio", "title")
    FUNCTION = "run"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True

    def run(self, song_id: str, format: str, song: int = 1, save_file: bool = True,
            max_wait_seconds: int = 600):
        ids = split_ids(song_id)
        sid = _pick(song_id, song)
        song = min(max(int(song), 1), len(ids))
        c = client()
        print(f"[Mozart] Load Audio: fetching {sid} as {format}")
        info = c.wait_song(sid, max_wait_seconds)
        # A fresh key per call: the download is free, and replaying an old key could return an expired link.
        try:
            dl = c.post(f"songs/{sid}/download", {"format": format}, idem="dl-" + uuid.uuid4().hex)
        except MozartError as exc:
            if exc.status != 409 or format in ("mp3", "wav"):
                raise
            print(f"[Mozart] Load Audio: {format} is only offered for mastered songs, using wav")
            format = "wav"
            dl = c.post(f"songs/{sid}/download", {"format": format}, idem="dl-" + uuid.uuid4().hex)
        url = dl.get("url")
        if not url:
            raise MozartError(f"Mozart gave no download link: {json.dumps(dl)[:300]}")
        data = fetch_bytes(url)
        title = str(info.get("title") or sid)
        audio = decode_audio(data)
        ui: dict[str, Any] = {"text": [f"{title} ({sid})"]}
        if save_file:
            ui["audio"] = [save_to_output(data, title, ids[0], format, song, subfolder=SUBFOLDER)]
        return {"ui": ui, "result": (audio, title)}


# --------------------------------------------------------------------- edits

class MozartCover:
    """Restyle a finished song, keeping its melody (hans-2-cover). Spends credits (27 per run)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "song_id": ("STRING", {"forceInput": True,
                                       "tooltip": "A song id (from Generate, Library ...) or source_id from "
                                                  "Mozart Upload."}),
                "song": SONG_INPUT,
                "prompt": ("STRING", {"multiline": True, "default": "",
                                      "tooltip": "The new style, mood and instruments."}),
                "run_number": RUN_NUMBER_FIXED,
            },
            "optional": {
                "lyrics": ("STRING", {"multiline": True, "default": ""}),
                "instrumental": ("BOOLEAN", {"default": False}),
                "title": ("STRING", {"default": ""}),
                "prompt_strength": SLIDER,
                "creative_variation": SLIDER,
                "dry_run": DRY_RUN,
                "has_key": HAS_KEY,
                # New widgets go last, so workflows saved before they existed keep their values.
                "max_credits": max_credits_input(0),
                "project_id": PROJECT_INPUT,
            },
        }

    RETURN_TYPES = JOB_TYPES
    RETURN_NAMES = JOB_NAMES
    FUNCTION = "run"
    CATEGORY = EDIT_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = "Makes 2 covers of a finished Mozart song in a new style (27 credits)."

    def run(self, song_id: str, song: int, prompt: str, run_number: int, lyrics: str = "",
            instrumental: bool = False, title: str = "", prompt_strength: float = -1.0,
            creative_variation: float = -1.0, project_id: str = "", dry_run: bool = False,
            has_key: bool | None = None, max_credits: int = 0):
        sid = _pick(song_id, song, uploads=True)
        up = upload_id_of(sid)
        prompt, lyrics = _clean(prompt), _clean(lyrics)
        if not prompt:
            raise MozartError("Write a prompt with the cover's new style.")
        if lyrics and instrumental:
            raise MozartError("Lyrics and instrumental can't be combined.")
        if up and not lyrics and not instrumental:
            raise MozartError("A cover of an uploaded file needs lyrics, or instrumental turned on.")
        _check_len("Prompt", prompt, 1000)
        _check_len("Lyrics", lyrics, 3000)
        c = client()
        if up:
            wait_upload(c, up)
            body: dict[str, Any] = {"source_upload_id": up, "prompt": prompt, "model": "hans-2-cover"}
        else:
            c.wait_song(sid)
            body = {"source_song_id": sid, "prompt": prompt, "model": "hans-2-cover"}
        if lyrics:
            body["lyrics"] = lyrics
        if instrumental:
            body["instrumental"] = True
        if _clean(title):
            body["title"] = _clean(title)[:200]
        for name, v in (("prompt_strength", prompt_strength), ("creative_variation", creative_variation)):
            if v is not None and v >= 0:
                body[name] = round(float(v), 3)
        if _clean(project_id):
            body["project_id"] = _clean(project_id)
        if dry_run:
            body["dry_run"] = True
        return start_job("covers", body, run_number, "Cover", c, max_credits)


class MozartEditSection:
    """Rewrite a 3-60 s section of a song (Mozart inpaint). Spends credits (33 per minute of song)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "song_id": ("STRING", {"forceInput": True,
                                       "tooltip": "A song id (from Generate, Library ...) or source_id from "
                                                  "Mozart Upload."}),
                "song": SONG_INPUT,
                "start_seconds": ("FLOAT", {"default": 30.0, "min": 0.0, "max": 600.0, "step": 0.5}),
                "end_seconds": ("FLOAT", {"default": 45.0, "min": 0.5, "max": 600.0, "step": 0.5}),
                "run_number": RUN_NUMBER_FIXED,
            },
            "optional": {
                "prompt": ("STRING", {"multiline": True, "default": "",
                                      "tooltip": "What changes: style, mood, instruments."}),
                "lyrics": ("STRING", {"multiline": True, "default": "",
                                      "tooltip": "New words for the section. Empty = keep the original words."}),
                "instrumental": ("BOOLEAN", {"default": False}),
                "title": ("STRING", {"default": ""}),
                "dry_run": DRY_RUN,
                "has_key": HAS_KEY,
                # New widgets go last, so workflows saved before they existed keep their values.
                "max_credits": max_credits_input(100),
                "project_id": PROJECT_INPUT,
            },
        }

    RETURN_TYPES = JOB_TYPES
    RETURN_NAMES = JOB_NAMES
    FUNCTION = "run"
    CATEGORY = EDIT_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Rewrites one section (3-60 s) of a finished song and returns 2 new full songs. "
                   "Mozart has no 'extend'; use this to change a part instead.")

    def run(self, song_id: str, song: int, start_seconds: float, end_seconds: float, run_number: int,
            prompt: str = "", lyrics: str = "", instrumental: bool = False, title: str = "",
            project_id: str = "", dry_run: bool = False, has_key: bool | None = None, max_credits: int = 100):
        sid = _pick(song_id, song, uploads=True)
        up = upload_id_of(sid)
        prompt, lyrics = _clean(prompt), _clean(lyrics)
        length = float(end_seconds) - float(start_seconds)
        if not 3 <= length <= 60:
            raise MozartError(f"The section is {length:g} s; it must be 3-60 s long.")
        if not prompt and not lyrics:
            raise MozartError("Give a prompt, lyrics, or both.")
        if lyrics and instrumental:
            raise MozartError("Lyrics and instrumental can't be combined.")
        if up and not lyrics and not instrumental:
            raise MozartError("Editing an uploaded file needs lyrics, or instrumental turned on.")
        c = client()
        info = wait_upload(c, up) if up else c.wait_song(sid)
        dur = info.get("duration_seconds")
        if dur and float(end_seconds) > float(dur):
            raise MozartError(f"end_seconds ({end_seconds:g}) is past the song's end ({float(dur):g} s).")
        body: dict[str, Any] = {("source_upload_id" if up else "source_song_id"): up or sid,
                                "start_seconds": round(float(start_seconds), 2),
                                "end_seconds": round(float(end_seconds), 2)}
        if prompt:
            body["prompt"] = prompt
        if lyrics:
            body["lyrics"] = lyrics
        if instrumental:
            body["instrumental"] = True
        if _clean(title):
            body["title"] = _clean(title)[:200]
        if _clean(project_id):
            body["project_id"] = _clean(project_id)
        if dry_run:
            body["dry_run"] = True
        return start_job("inpaints", body, run_number, "Edit Section", c, max_credits)


# --------------------------------------------------------------------- stems

def _expired(output: dict[str, Any], now: datetime | None = None) -> bool:
    exp = output.get("url_expires_at")
    if not exp:
        return False
    try:
        when = datetime.fromisoformat(str(exp).replace("Z", "+00:00"))
    except ValueError:
        return False
    return when <= (now or datetime.now(timezone.utc))


def stem_outputs(job: dict[str, Any]) -> list[dict[str, Any]]:
    """Stem files of a stems job. Accepts type 'stem', and labelled 'audio' outputs in case the API
    reports a part that way."""
    return [o for o in job.get("outputs") or [] if isinstance(o, dict)
            and (o.get("type") == "stem" or (o.get("type") == "audio" and o.get("label")))]


SILENT_NOTE = ("Mozart leaves out stems that are silent, so a song without singing has no vocals stem. "
               "Listen to the song with Mozart Load Audio to check.")


def find_stem(outputs: list[dict[str, Any]], label: str) -> dict[str, Any] | None:
    want = label.strip().lower()
    exact = [o for o in outputs if str(o.get("label") or "").lower() == want]
    if exact:
        return exact[0]
    part = [o for o in outputs if want in str(o.get("label") or "").lower()
            and not (want == "vocals" and "backing" in str(o.get("label") or "").lower())]
    return part[0] if part else None


def _job_result(job: dict[str, Any]) -> dict[str, Any]:
    status = job.get("status")
    if status != "succeeded":
        err = job.get("error") or {}
        raise MozartError(f"Mozart job {job.get('id')} {status}: {err.get('message') or 'no details'}"
                          + (f" ({err.get('next_step')})" if err.get("next_step") else "")
                          + (" Credits were refunded." if job.get("credits_refunded") else ""))
    return job


class MozartStems:
    """Split a finished song into stems. Spends credits (about 23 per minute of song)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "song_id": ("STRING", {"forceInput": True}),
                "song": SONG_INPUT,
                "mode": (["twoStem", "fourStem"], {"default": "twoStem",
                         "tooltip": "twoStem = vocals + instrumental (+ backing vocals). "
                                    "fourStem = up to nine labelled instruments."}),
                "run_number": RUN_NUMBER_FIXED,
                "max_wait_seconds": WAIT_INPUT,
            },
            "optional": {"dry_run": DRY_RUN, "has_key": HAS_KEY, "max_credits": max_credits_input(100)},
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("stems_json", "labels", "summary")
    FUNCTION = "run"
    CATEGORY = EDIT_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = "Splits a song into stems. Use Mozart Load Stem to load each part."

    def run(self, song_id: str, song: int, mode: str, run_number: int, max_wait_seconds: int,
            dry_run: bool = False, has_key: bool | None = None, max_credits: int = 100):
        sid = _pick(song_id, song)
        c = client()
        c.wait_song(sid, max_wait_seconds)
        body: dict[str, Any] = {"mode": mode}
        path = f"songs/{sid}/stems"
        if dry_run:
            out = start_job(path, {**body, "dry_run": True}, run_number, "Stems", c)
            return {"ui": out["ui"], "result": (_skip(), _skip(), out["ui"]["text"][0])}
        check_price(c, path, body, max_credits, "Stems")
        res = post_job(c, path, body, run_number, "Stems")
        job_id = str((res.get("job") or {}).get("id") or "")
        if not job_id:
            raise MozartError(f"Mozart started no stems job: {json.dumps(res)[:300]}")
        print(f"[Mozart] Stems: splitting {sid} ({mode}), job {job_id}")
        job = _job_result(c.wait_jobs([job_id], "complete", max_wait_seconds)[0])
        try:  # The full job (free) in case the wait reply listed fewer outputs.
            full = c.get(f"jobs/{job_id}")
            if len(stem_outputs(full)) >= len(stem_outputs(job)):
                job = full
        except MozartError:
            pass
        stems = stem_outputs(job)
        print("[Mozart] Stems: outputs " + ", ".join(
            f"{o.get('type')}:{o.get('label')}" for o in job.get("outputs") or [] if isinstance(o, dict)))
        if not stems:
            raise MozartError(f"The stems job finished without stems: {json.dumps(job)[:300]}")
        labels = [str(s.get("label") or "?") for s in stems]
        summary = f"Stems job {job_id}: {len(stems)} stems ({', '.join(labels)})" + (
            f", {job['credits_charged']} credits" if job.get("credits_charged") is not None else "")
        if not any("vocal" in lb.lower() for lb in labels):
            summary += f"\nNo vocals stem. {SILENT_NOTE}"
        print(f"[Mozart] {summary}")
        return {"ui": {"text": [summary]},
                "result": (json.dumps(job, indent=2, ensure_ascii=False), ",".join(labels), summary)}


class MozartLoadStem:
    """Load one stem from Mozart Stems as ComfyUI AUDIO. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "stems_json": ("STRING", {"forceInput": True}),
                "label": ("STRING", {"default": "vocals",
                          "tooltip": "Stem label, e.g. vocals, instrumental, drums, bass. "
                                     "Mozart Stems lists the labels it got."}),
            },
            "optional": {
                "save_file": ("BOOLEAN", {"default": True}),
                "if_missing": (["skip", "error"], {"default": "skip",
                               "tooltip": "When the split has no such stem (Mozart leaves out silent "
                                          "ones): 'skip' quietly skips the nodes after this one."}),
            },
        }

    RETURN_TYPES = ("AUDIO", "STRING")
    RETURN_NAMES = ("audio", "label")
    FUNCTION = "run"
    CATEGORY = EDIT_CATEGORY
    OUTPUT_NODE = True

    def run(self, stems_json: str, label: str, save_file: bool = True, if_missing: str = "skip"):
        try:
            job = json.loads(stems_json)
        except ValueError:
            raise MozartError("stems_json must come from Mozart Stems.") from None
        if not isinstance(job, dict) or not job.get("id"):
            raise MozartError("stems_json is empty. (Was Mozart Stems a dry run?)")
        stem = find_stem(stem_outputs(job), label)
        if not stem or _expired(stem) or not stem.get("url"):
            # Ask for the job again (free): links are short-lived, and the list may have grown.
            job = client().get(f"jobs/{job['id']}")
            stem = find_stem(stem_outputs(job), label)
        if not stem or not stem.get("url"):
            have = ", ".join(str(s.get("label")) for s in stem_outputs(job)) or "nothing"
            msg = f"No '{label}' stem in this split. It has: {have}. {SILENT_NOTE}"
            if if_missing == "error":
                raise MozartError(msg)
            print(f"[Mozart] Load Stem: {msg} Skipping the nodes after this one.")
            return {"ui": {"text": [msg]}, "result": (_skip(), _skip())}
        data = fetch_bytes(stem["url"])
        name = str(stem.get("label") or label)
        audio = decode_audio(data)
        ui: dict[str, Any] = {"text": [name]}
        if save_file:
            ext = "wav" if data[:4] == b"RIFF" else ("flac" if data[:4] == b"fLaC" else "mp3")
            ui["audio"] = [save_to_output(data, f"stem_{name}", str(job["id"]), ext, 1, subfolder=SUBFOLDER)]
        return {"ui": ui, "result": (audio, name)}


class MozartMaster:
    """Master a finished song for release loudness. Spends 725 credits per song and replaces the
    song's audio for good, so it has three guards: dry_run is on by default, the price must be typed
    into 'confirm', and the unmastered audio is saved as wav first."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "song_id": ("STRING", {"forceInput": True}),
                "song": SONG_INPUT,
                "confirm": ("STRING", {"default": "",
                            "tooltip": "Type the price shown by the dry run (725) to allow mastering. "
                                       "Anything else stops the node without spending."}),
                "run_number": RUN_NUMBER_FIXED,
                "max_wait_seconds": WAIT_INPUT,
            },
            "optional": {
                "dry_run": ("BOOLEAN", {"default": True,
                            "tooltip": "On = only show the price. Turn off, and type the price into "
                                       "confirm, to master."}),
                "keep_unmastered": ("BOOLEAN", {"default": True,
                                    "tooltip": "Save the unmastered song as wav to output/mozart first. "
                                               "Mozart can't give it back after mastering."}),
                "has_key": HAS_KEY,
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("song_id", "summary", "job_json")
    FUNCTION = "run"
    CATEGORY = EDIT_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Masters a song in place (725 credits). Mozart Load Audio then gets the master, and "
                   "flac and m4a work for it.")

    def run(self, song_id: str, song: int, confirm: str, run_number: int, max_wait_seconds: int,
            dry_run: bool = True, keep_unmastered: bool = True, has_key: bool | None = None):
        sid = _pick(song_id, song)
        c = client()
        info = c.wait_song(sid, max_wait_seconds)
        path = f"songs/{sid}/master"
        est = (c.post(path, {"dry_run": True}, idem="dry-" + uuid.uuid4().hex).get("estimate") or {})
        price, bal = est.get("credits_required"), est.get("balance")
        price_txt = f"{price:g}" if isinstance(price, (int, float)) else "?"
        title = str(info.get("title") or sid)
        if dry_run:
            text = (f"Dry run: mastering '{title}' costs {price_txt} credits (balance {bal}). Nothing was "
                    f"started. To master: turn off dry_run and type {price_txt} into confirm.")
            print(f"[Mozart] Master: {text}")
            return {"ui": {"text": [text]}, "result": (_skip(), text, json.dumps(est))}
        if not isinstance(price, (int, float)) or _clean(confirm) != price_txt:
            raise MozartError(f"Mastering costs {price_txt} credits. Type {price_txt} into confirm to allow it. "
                              "Nothing was spent.")
        if isinstance(bal, (int, float)) and price > bal:
            raise MozartError(f"Mastering costs {price_txt} credits but your balance is {bal:g}. Nothing was spent.")
        if keep_unmastered:
            dl = c.post(f"songs/{sid}/download", {"format": "wav"}, idem="dl-" + uuid.uuid4().hex)
            if not dl.get("url"):
                raise MozartError("Could not get the unmastered wav, so mastering was not started.")
            saved = save_to_output(fetch_bytes(dl["url"]), f"{title}_unmastered", sid, "wav", 1,
                                   subfolder=SUBFOLDER)
            print(f"[Mozart] Master: kept the unmastered song as output/mozart/{saved['filename']}")
        print(f"[Mozart] Master: mastering {sid} for {price_txt} credits (run_number {run_number})")
        res = post_job(c, path, {}, run_number, "Master")
        job_id = str((res.get("job") or {}).get("id") or "")
        if not job_id:
            raise MozartError(f"Mozart started no master job: {json.dumps(res)[:300]}")
        job = _job_result(c.wait_jobs([job_id], "complete", max_wait_seconds)[0])
        text = (f"Mastered '{title}' ({sid})" + (f", {job['credits_charged']} credits" if job.get("credits_charged")
                is not None else "") + ". Load it with Mozart Load Audio.")
        print(f"[Mozart] {text}")
        return {"ui": {"text": [text]}, "result": (sid, text, json.dumps(job, indent=2, ensure_ascii=False))}


class MozartMidi:
    """Turn a finished song into MIDI and save it to output/mozart. Spends credits (16 per run)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "song_id": ("STRING", {"forceInput": True,
                                       "tooltip": "A song id (from Generate, Library ...) or source_id from "
                                                  "Mozart Upload."}),
                "song": SONG_INPUT,
                "run_number": RUN_NUMBER_FIXED,
                "max_wait_seconds": WAIT_INPUT,
            },
            "optional": {"dry_run": DRY_RUN, "has_key": HAS_KEY, "max_credits": max_credits_input(0)},
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("midi_path", "job_json")
    FUNCTION = "run"
    CATEGORY = EDIT_CATEGORY
    OUTPUT_NODE = True

    def run(self, song_id: str, song: int, run_number: int, max_wait_seconds: int, dry_run: bool = False,
            has_key: bool | None = None, max_credits: int = 0):
        sid = _pick(song_id, song, uploads=True)
        up = upload_id_of(sid)
        c = client()
        if up:
            info = wait_upload(c, up, max_wait_seconds)
            info = {"title": Path(str(info.get("filename") or up)).stem}
            body: dict[str, Any] = {"upload_id": up}
        else:
            info = c.wait_song(sid, max_wait_seconds)
            body = {"song_id": sid}
        if dry_run:
            out = start_job("midi", {**body, "dry_run": True}, run_number, "MIDI", c)
            return {"ui": out["ui"], "result": (_skip(), out["result"][4])}
        check_price(c, "midi", body, max_credits, "MIDI")
        res = post_job(c, "midi", body, run_number, "MIDI")
        job_id = str((res.get("job") or {}).get("id") or "")
        if not job_id:
            raise MozartError(f"Mozart started no MIDI job: {json.dumps(res)[:300]}")
        job = _job_result(c.wait_jobs([job_id], "complete", max_wait_seconds)[0])
        outs = [o for o in job.get("outputs") or [] if isinstance(o, dict) and o.get("type") == "midi" and o.get("url")]
        if not outs:
            raise MozartError(f"The MIDI job finished without a file: {json.dumps(job)[:300]}")
        files = []
        for n, o in enumerate(outs, 1):
            data = fetch_bytes(o["url"])
            title = re.sub(r"[^A-Za-z0-9 _.-]+", "", str(info.get("title") or sid)).strip().replace(" ", "_")[:60]
            suffix = f"-{_slug(o.get('label'))}" if o.get("label") else (f"-{n}" if len(outs) > 1 else "")
            files.append(_save_bytes(data, f"{title or 'mozart'}_{(up or sid)[:8]}{suffix}.mid"))
        text = "Saved " + ", ".join(str(f) for f in files)
        print(f"[Mozart] MIDI: {text}")
        return {"ui": {"text": [text]},
                "result": (";".join(str(f) for f in files), json.dumps(job, indent=2, ensure_ascii=False))}


def _slug(text: Any) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(text)).strip("_")[:30]


def _save_bytes(data: bytes, filename: str) -> Path:
    try:
        import folder_paths  # type: ignore
        out_dir = folder_paths.get_output_directory()
    except Exception:
        out_dir = "output"
    folder = Path(out_dir) / SUBFOLDER
    folder.mkdir(parents=True, exist_ok=True)
    (folder / filename).write_bytes(data)
    return folder / filename


NODE_CLASS_MAPPINGS = {
    "MozartApiKey": MozartApiKey,
    "MozartAccount": MozartAccount,
    "MozartGenerate": MozartGenerate,
    "MozartInstrumentLoop": MozartInstrumentLoop,
    "MozartWait": MozartWait,
    "MozartLoadAudio": MozartLoadAudio,
    "MozartCover": MozartCover,
    "MozartEditSection": MozartEditSection,
    "MozartStems": MozartStems,
    "MozartLoadStem": MozartLoadStem,
    "MozartMidi": MozartMidi,
    "MozartMaster": MozartMaster,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "MozartApiKey": "Mozart API Key",
    "MozartAccount": "Mozart Account",
    "MozartGenerate": "Mozart Generate",
    "MozartInstrumentLoop": "Mozart Instrument Loop",
    "MozartWait": "Mozart Wait",
    "MozartLoadAudio": "Mozart Load Audio",
    "MozartCover": "Mozart Cover",
    "MozartEditSection": "Mozart Edit Section",
    "MozartStems": "Mozart Stems",
    "MozartLoadStem": "Mozart Load Stem",
    "MozartMidi": "Mozart MIDI",
    "MozartMaster": "Mozart Master",
}
