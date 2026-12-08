"""Free analysis nodes: tempo/key/sections, word timings (SRT/LRC), and questions about a song.

None of these spend credits. Each runs Suno's own model in the background the first time
and answers `processing` until it is done, so the nodes poll for a while.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from .generate import CATEGORY, SunoError, pick_id
from . import generate as _g
from .mcp_client import MCPError

AN_CATEGORY = f"{CATEGORY}/analysis"
SONG_INPUT = ("INT", {"default": 1, "min": 1, "max": 50, "tooltip": "Which song when several ids come in."})
WAIT_INPUT = ("INT", {"default": 240, "min": 10, "max": 1800,
                      "tooltip": "How long to wait for Suno to finish the analysis."})


def poll(tool: str, args: dict[str, Any], max_wait_s: int, client=None, sleep=None,
         interval: float = 5.0) -> dict[str, Any]:
    """Call a read-only tool until its status leaves 'processing' (or time runs out)."""
    client = client or _g.shared_client()
    sleep = sleep or time.sleep
    deadline = time.monotonic() + max_wait_s
    while True:
        try:
            result = client.call_tool(tool, args)
        except MCPError as exc:
            raise SunoError(str(exc)) from None
        if str(result.get("status", "")).lower() != "processing":
            return result
        if time.monotonic() >= deadline:
            raise SunoError(f"Suno is still working on it after {max_wait_s} s. Run the node again in a "
                            "minute; it is free.")
        sleep(interval)


def _num(*values: Any) -> float | None:
    for v in values:
        try:
            if v is not None and v != "":
                return float(v)
        except (TypeError, ValueError):
            continue
    return None


def _get(d: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if isinstance(d, dict) and d.get(k) not in (None, ""):
            return d[k]
    return None


def _shape(d: Any) -> str:
    """Keys and status of a reply, for the console (never the whole reply)."""
    if not isinstance(d, dict):
        return type(d).__name__
    return "keys " + ", ".join(sorted(map(str, d))) + (f"; status {d.get('status')}" if "status" in d else "")


def _fmt_s(t: float | None) -> str:
    if t is None:
        return "?"
    m, s = divmod(float(t), 60)
    return f"{int(m)}:{s:05.2f}"


# ---------------------------------------------------------------- analysis

def summarize_analysis(a: dict[str, Any]) -> dict[str, Any]:
    timing = a.get("timing") if isinstance(a.get("timing"), dict) else a
    bpm = _num(_get(timing, "bpm", "tempo"), _get(a, "bpm", "tempo"))
    key = _get(timing, "key") or _get(a, "key") or ""
    if isinstance(key, dict):
        key = " ".join(str(v) for v in (key.get("tonic") or key.get("root"), key.get("mode") or key.get("scale")) if v)
    meter = _get(timing, "time_signature", "meter") or _get(a, "time_signature", "meter") or ""
    if isinstance(meter, dict):
        meter = f"{meter.get('numerator', '?')}/{meter.get('denominator', '?')}"
    sections = _get(timing, "sections") or _get(a, "sections") or []
    beats = _get(timing, "beats") or _get(a, "beats") or []
    terms = _get(a, "terms") or []
    labels = _get(a, "labels") or {}
    lines = []
    t = 0.0
    for s in sections if isinstance(sections, list) else []:
        if not isinstance(s, dict):
            continue
        start = _num(_get(s, "start_s", "start", "start_time"))
        dur = _num(_get(s, "duration_s", "duration"))
        start = t if start is None else start
        lines.append(f"{_fmt_s(start)}  {s.get('label') or s.get('name') or '?'}" + (f"  ({dur:.1f} s)" if dur else ""))
        t = start + (dur or 0.0)
    if isinstance(terms, list):
        terms = ", ".join(str(x.get("term", x) if isinstance(x, dict) else x) for x in terms)
    if isinstance(labels, dict):
        labels = ", ".join(f"{k}: {v if not isinstance(v, list) else '/'.join(map(str, v))}" for k, v in labels.items())
    elif isinstance(labels, list):
        labels = ", ".join(_label_text(x) for x in labels)
    return {"bpm": bpm or 0.0, "key": str(key), "meter": str(meter), "sections": "\n".join(lines),
            "beats": beats if isinstance(beats, list) else [], "tags": "; ".join(x for x in (terms, labels) if x)}


def _label_text(x: Any) -> str:
    """{'label': 'vocal:singing', 'probability': 0.99} -> 'singing 99%'."""
    if not isinstance(x, dict):
        return str(x)
    name = str(x.get("label") or x.get("name") or x.get("tag") or "?").rsplit(":", 1)[-1].replace("_", " ")
    p = _num(_get(x, "probability", "score", "confidence"))
    return f"{name} {round(p * 100)}%" if p is not None and p <= 1 else (f"{name} {p:g}" if p is not None else name)


class SunoAnalyze:
    """Tempo, key, meter, beats, sections and a description of how a song sounds. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"clip_id": ("STRING", {"forceInput": True}), "song": SONG_INPUT,
                             "max_wait_seconds": WAIT_INPUT}}

    RETURN_TYPES = ("FLOAT", "STRING", "STRING", "STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("bpm", "key", "time_signature", "sections", "tags", "beats_json", "raw_json")
    FUNCTION = "run"
    CATEGORY = AN_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Suno's analysis of a song: BPM, key, meter, every beat (for cutting video on downbeats), "
                   "the sections, and tags for the voice, instruments, genre and mood. Spends no credits.")

    def run(self, clip_id: str, song: int, max_wait_seconds: int):
        cid = pick_id(clip_id, song)
        print(f"[Suno] Analyze: {cid}")
        a = poll("audio-analysis", {"id": cid}, max_wait_seconds)
        print(f"[Suno] Analyze: reply {_shape(a)}")
        if str(a.get("status", "")).lower() == "unavailable":
            text = "Suno couldn't analyse this song, so the outputs are empty. The rest of the workflow ran."
            print(f"[Suno] Analyze: {text}")
            return {"ui": {"text": [text]},
                    "result": (0.0, "", "", "", "", "[]", json.dumps(a, indent=2, ensure_ascii=False))}
        s = summarize_analysis(a)
        text = (f"{s['bpm']:.1f} BPM, key {s['key'] or '?'}, {s['meter'] or '?'}\n"
                + (s["sections"] + "\n" if s["sections"] else "") + (s["tags"] or ""))
        return {"ui": {"text": [text.strip()]},
                "result": (float(s["bpm"]), s["key"], s["meter"], s["sections"], s["tags"],
                           json.dumps(s["beats"], ensure_ascii=False), json.dumps(a, indent=2, ensure_ascii=False))}


# ----------------------------------------------------------- lyric timing

_CUE = re.compile(r"^\s*\[[^\]]*\]\s*$")


def word_items(result: dict[str, Any]) -> list[dict[str, Any]]:
    words = result.get("words") or result.get("aligned_words") or result.get("alignment") or []
    return [w for w in words if isinstance(w, dict)] if isinstance(words, list) else []


def word_times(w: dict[str, Any]) -> tuple[float | None, float | None]:
    span = w.get("span") if isinstance(w.get("span"), (list, dict)) else None
    if isinstance(span, list) and len(span) == 2:
        return _num(span[0]), _num(span[1])
    if isinstance(span, dict):
        return _num(_get(span, "start_s", "start")), _num(_get(span, "end_s", "end"))
    return _num(_get(w, "start_s", "start", "start_time")), _num(_get(w, "end_s", "end", "end_time"))


_SPACE_BEFORE_PUNCT = re.compile(r"\s+([,.!?;:)\]])")


def lyric_lines(words: list[dict[str, Any]]) -> list[tuple[float, float, str]]:
    """Group aligned words into sung lines (start, end, text); bracket cues are dropped."""
    lines: list[tuple[float, float, str]] = []
    cur: list[str] = []
    start = end = None
    # Suno sends sub-word tokens ('pi', 'cks ') whose own spaces mark the word ends. Only when no
    # token carries a space are the tokens whole words that need a space between them.
    spaced = any(str(w.get("word") or w.get("text") or "") != str(w.get("word") or w.get("text") or "").strip()
                 for w in words)

    def flush():
        nonlocal cur, start, end
        text = " ".join(("".join(cur) if spaced else " ".join(cur)).split())
        text = _SPACE_BEFORE_PUNCT.sub(r"\1", text)
        if text and start is not None:
            lines.append((start, end if end is not None else start, text))
        cur, start, end = [], None, None

    for w in words:
        raw = str(w.get("word") or w.get("text") or "")
        s, e = word_times(w)
        pieces = raw.split("\n")
        for i, piece in enumerate(pieces):
            if i > 0:
                flush()
            if not piece.strip() or _CUE.match(piece):
                continue
            if start is None:
                start = s
            end = e if e is not None else end
            cur.append(piece if spaced else piece.strip())
    flush()
    return lines


def _srt_time(t: float) -> str:
    ms = int(round(max(t, 0.0) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def to_srt(lines: list[tuple[float, float, str]]) -> str:
    return "\n".join(f"{n}\n{_srt_time(s)} --> {_srt_time(max(e, s + 0.5))}\n{text}\n"
                     for n, (s, e, text) in enumerate(lines, 1))


def to_lrc(lines: list[tuple[float, float, str]], title: str = "") -> str:
    head = [f"[ti:{title}]"] if title else []
    body = []
    for s, _, text in lines:
        m, sec = divmod(max(s, 0.0), 60)
        body.append(f"[{int(m):02d}:{sec:05.2f}]{text}")
    return "\n".join(head + body) + "\n"


def _output_folder() -> Path:
    try:
        import folder_paths  # type: ignore
        return Path(folder_paths.get_output_directory()) / "suno"
    except Exception:
        return Path("output") / "suno"


class SunoLyricTiming:
    """When each word is sung: karaoke and subtitle files (.srt, .lrc). Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"clip_id": ("STRING", {"forceInput": True}), "song": SONG_INPUT,
                             "save_files": ("BOOLEAN", {"default": True,
                                            "tooltip": "Save <id>.srt and <id>.lrc to output/suno."}),
                             "max_wait_seconds": WAIT_INPUT}}

    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("srt", "lrc", "words_json")
    FUNCTION = "run"
    CATEGORY = AN_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Suno's word timings for a song's lyrics, as SRT subtitles and LRC karaoke text. A song made "
                   "in the last ten minutes may still be processing. Spends no credits.")

    def run(self, clip_id: str, song: int, save_files: bool, max_wait_seconds: int):
        cid = pick_id(clip_id, song)
        print(f"[Suno] Lyric Timing: {cid}")
        res = poll("audio-lyrics-alignment", {"id": cid}, max_wait_seconds)
        print(f"[Suno] Lyric Timing: reply {_shape(res)}")
        if str(res.get("status", "")).lower() == "unavailable":
            # A final answer from Suno, not an error: instrumentals, sounds, uploads and songs Suno
            # never aligned have no timings. Give empty outputs so the rest of the workflow runs.
            text = ("Suno has no word timings for this song (an instrumental, a sound, an upload, or a song "
                    "Suno never aligned). SRT and LRC are empty; the rest of the workflow ran. Opening the "
                    "song's lyrics on suno.com, or trying again tomorrow, can make Suno align it.")
            print(f"[Suno] Lyric Timing: {text}")
            return {"ui": {"text": [text]}, "result": ("", "", "[]")}
        words = word_items(res)
        if not words and res.get("status") == "complete":
            print("[Suno] Lyric Timing: Suno says complete but sent no words (an instrumental?)")
        lines = lyric_lines(words)
        srt, lrc = to_srt(lines), to_lrc(lines, str(res.get("title") or ""))
        note = f"{len(words)} words, {len(lines)} lines" + ("" if words else " (instrumental?)")
        if save_files and lines:
            folder = _output_folder()
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{cid[:8]}.srt").write_text(srt, encoding="utf-8")
            (folder / f"{cid[:8]}.lrc").write_text(lrc, encoding="utf-8")
            note += f". Saved {cid[:8]}.srt and .lrc to {folder}"
        return {"ui": {"text": [note + "\n\n" + lrc[:1500]]},
                "result": (srt, lrc, json.dumps(words, ensure_ascii=False))}


# ------------------------------------------------------------------ listen

_JSON_BLOCK = re.compile(r"```json\s*(.*?)```", re.S)


def answer_json(answer: str) -> str:
    blocks = _JSON_BLOCK.findall(answer or "")
    if not blocks:
        return ""
    try:
        return json.dumps(json.loads(blocks[-1]), indent=2, ensure_ascii=False)
    except ValueError:
        return blocks[-1].strip()


class SunoListen:
    """Ask Suno's music agent a question about a song. Free (200 questions a day)."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "clip_id": ("STRING", {"forceInput": True}), "song": SONG_INPUT,
            "question": ("STRING", {"multiline": True,
                                    "default": "Describe the genre, mood, instruments and vocals. "
                                               "End with a JSON block with bpm, key and mood.",
                                    "tooltip": "Anything you can hear. Ask for a JSON block and name the "
                                               "fields to get data in answer_json."}),
            "max_wait_seconds": WAIT_INPUT}}

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("answer", "answer_json")
    FUNCTION = "run"
    CATEGORY = AN_CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Suno's music agent listens to a finished song and answers your question in text. "
                   "Spends no credits; Suno allows 200 questions a day and 5 open at once.")

    def run(self, clip_id: str, song: int, question: str, max_wait_seconds: int):
        cid = pick_id(clip_id, song)
        if not question.strip():
            raise SunoError("Write a question.")
        client = _g.shared_client()
        try:
            started = client.call_tool("audio-listen", {"id": cid, "question": question.strip()[:2000]})
        except MCPError as exc:
            raise SunoError(str(exc)) from None
        listen_id = str(started.get("id") or started.get("listen_id") or "")
        if not listen_id:
            raise SunoError(f"Suno gave no listen id: {json.dumps(started)[:300]}")
        res = started if started.get("answer") else poll("audio-listen-wait", {"id": listen_id},
                                                         max_wait_seconds, client, interval=1.0)
        if str(res.get("status", "")).lower() == "error":
            raise SunoError(f"Suno couldn't answer: {res.get('error') or res.get('reason') or 'unknown'}")
        answer = str(res.get("answer") or res.get("text") or "")
        return {"ui": {"text": [answer]}, "result": (answer, answer_json(answer))}


NODE_CLASS_MAPPINGS = {
    "SunoAnalyze": SunoAnalyze,
    "SunoLyricTiming": SunoLyricTiming,
    "SunoListen": SunoListen,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "SunoAnalyze": "Suno Analyze",
    "SunoLyricTiming": "Suno Lyric Timing",
    "SunoListen": "Suno Listen",
}
