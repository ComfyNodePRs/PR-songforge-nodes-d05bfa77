"""Mozart through its MCP server (https://api.mozartai.com/mcp), signed in with a Mozart account.

This is the second way to reach Mozart. The REST nodes ("Mozart Generate" and friends) need an
API key and API credits; these nodes use your Mozart plan credits instead (Creator plan or
higher), and Mozart's MCP create_song takes extra sliders the REST API does not.

Mozart doesn't publish the tools' exact input schemas, so every call reads the live schema
(tools/list) and sends only the arguments the tool says it takes. Replies are plain text plus
structuredContent; ids are looked for in both.
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any

from . import oauth
from .generate import RUN_NUMBER_INPUT, decode_audio, fetch_bytes, idempotency_key, save_to_output, skip_output
from .mcp_client import MCPClient, MCPError

CATEGORY = "Mozart/MCP (plan credits)"
P = oauth.MOZART
SUBFOLDER = "mozart"
VOCALS = ["auto", "male", "female", "neutral"]
SLIDER = ("FLOAT", {"default": -1.0, "min": -1.0, "max": 1.0, "step": 0.05,
                    "tooltip": "-1 = let Mozart decide. 0 to 1 otherwise."})
SIGNED_IN = ("BOOLEAN", {"forceInput": True,
                         "tooltip": "Connect from Mozart Sign In so this runs after sign-in."})
# Tools that cost nothing; the generic node only calls these.
FREE_TOOLS = ("whoami", "get_credit_balance", "get_limits", "list_models", "list_songs", "get_song",
              "get_job", "get_waveform", "get_download_link", "estimate_cost", "write_lyrics",
              "update_song", "cancel_job")
# Mozart's live tool list (2026-12-08): get_job(job_ids, wait_seconds, until),
# create_song(prompt, lyrics, instrumental, title, model, duration_seconds, prompt_strength,
# lyrics_strength, creative_variation, vocal_gender, project_id, dry_run, idempotency_key).
DONE = {"succeeded", "completed", "complete", "done", "success"}
FAILED = {"failed", "error", "canceled", "cancelled", "expired"}

_client: MCPClient | None = None
_schemas: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()


def client() -> MCPClient:
    global _client
    with _lock:
        if _client is None:
            _client = MCPClient(provider=P)
        return _client


def reset_client() -> None:
    global _client
    with _lock:
        _client = None
        _schemas.clear()


def schemas(c: MCPClient | None = None) -> dict[str, dict[str, Any]]:
    """Input schemas by tool name, read once per session."""
    if not _schemas:
        for tool in (c or client()).list_tools():
            if isinstance(tool, dict) and tool.get("name"):
                _schemas[tool["name"]] = tool.get("inputSchema") or {}
    return _schemas


def props(tool: str, c: MCPClient | None = None) -> dict[str, Any] | None:
    """The tool's argument names, or None when Mozart doesn't list the tool."""
    s = schemas(c).get(tool)
    if s is None:
        return None
    return s.get("properties") or {}


def fit_args(tool: str, args: dict[str, Any], c: MCPClient | None = None) -> tuple[dict[str, Any], list[str]]:
    """Keep only the arguments the tool takes. Returns (args, names that were dropped)."""
    p = props(tool, c)
    if p is None:
        raise MCPError(f"Mozart's MCP server has no tool '{tool}'. Run Mozart Sign In to check the connection.")
    if not p:  # schema without properties: send as is
        return dict(args), []
    kept = {k: v for k, v in args.items() if k in p}
    return kept, [k for k in args if k not in p]


def key_name(tool: str, c: MCPClient | None = None) -> str | None:
    """Name of the tool's idempotency argument, if it has one."""
    for name in props(tool, c) or {}:
        if "idempotency" in name.lower():
            return name
    return None


def _walk(value: Any):
    if isinstance(value, dict):
        yield value
        for v in value.values():
            yield from _walk(v)
    elif isinstance(value, list):
        for v in value:
            yield from _walk(v)


def find_job(result: dict[str, Any]) -> dict[str, Any]:
    """The job object in a reply: result['job'], or the reply itself when it looks like a job."""
    if isinstance(result.get("job"), dict):
        return result["job"]
    jobs = result.get("jobs")
    if isinstance(jobs, list) and jobs and isinstance(jobs[0], dict):
        return jobs[0]
    return result


def job_id_of(result: dict[str, Any]) -> str | None:
    job = find_job(result)
    for key in ("job_id", "id"):
        if job is not result or key == "job_id" or "status" in job:
            v = job.get(key)
            if isinstance(v, str) and v:
                return v
    for d in _walk(result):
        if isinstance(d.get("job_id"), str):
            return d["job_id"]
    m = re.search(r"\bjob[ _-]?id[\"':\s]+([A-Za-z0-9_-]{6,})", str(result.get("_text") or result.get("text") or ""),
                  re.I)
    return m.group(1) if m else None


def song_ids_of(result: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for d in _walk(result):
        for key in ("song_ids", "songIds"):
            v = d.get(key)
            if isinstance(v, list):
                out += [str(x) for x in v if x and str(x) not in out]
        v = d.get("song_id")
        if isinstance(v, str) and v and v not in out:
            out.append(v)
    if not out:
        for d in _walk(result.get("songs") or []):
            if isinstance(d.get("id"), str) and d["id"] not in out:
                out.append(d["id"])
    return out


def status_of(result: dict[str, Any]) -> str:
    return str(find_job(result).get("status") or "").lower()


def price_of(result: dict[str, Any]) -> Any:
    for d in _walk(result):
        for key in ("credits_required", "required_credits", "credits", "price", "total_credits",
                    "estimated_credits", "cost", "credits_charged"):
            if isinstance(d.get(key), (int, float)):
                return d[key]
    return None


def _text(result: dict[str, Any]) -> str:
    return str(result.get("_text") or result.get("text") or "").strip()


def wait_job(c: MCPClient, job_id: str, max_wait_s: int, sleep=time.sleep) -> dict[str, Any]:
    """Call get_job (which itself waits up to 8 s) until the job is done or max_wait_s passes."""
    p = props("get_job", c) or {}
    if "job_ids" in p and "job_id" not in p:
        args: dict[str, Any] = {"job_ids": [job_id]}
        if "wait_seconds" in p:
            args["wait_seconds"] = 8
    else:
        args = {"job_id" if ("job_id" in p or not p) else next(iter(p)): job_id}
    deadline = time.monotonic() + max_wait_s
    while True:
        try:
            from .mozart_client import check_interrupted
            check_interrupted()
        except ImportError:
            pass
        res = c.call_tool("get_job", args)
        st = status_of(res)
        if st in DONE:
            return res
        if st in FAILED:
            err = find_job(res).get("error") or _text(res)
            raise MCPError(f"Mozart job {job_id} {st}: {str(err)[:300]}")
        if time.monotonic() >= deadline:
            raise MCPError(f"Mozart job {job_id} is still '{st or 'running'}' after {max_wait_s} s. "
                           "Run again with the same inputs and run_number: Mozart returns the same job "
                           "without a new charge.")
        sleep(1.0)


def _clean(text: str) -> str:
    return (text or "").strip()


# ------------------------------------------------------------------ nodes

def _status_text(c: MCPClient | None = None) -> str:
    st = oauth.status(P)
    if not st["signed_in"]:
        return "Not signed in to Mozart (MCP). Set action to 'sign in' and run this node."
    lines = ["Signed in to Mozart (MCP)."]
    try:
        c = c or client()
        for tool in ("whoami", "get_credit_balance"):
            res = c.call_tool(tool, {})
            lines.append(_text(res) or json.dumps({k: v for k, v in res.items() if k != "_text"})[:400])
    except Exception as exc:  # noqa: BLE001 - shown to the user
        lines.append(f"(Could not read the account: {exc})")
    lines.append(f"Credentials file: {st['credentials_file']}")
    return "\n".join(lines)


class MozartMCPSignIn:
    """Connect ComfyUI to your Mozart account (OAuth in your browser). Uses plan credits, no API key."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "action": (["status", "sign in", "sign in again", "finish with pasted URL", "sign out"],
                           {"default": "sign in"}),
                "open_browser": ("BOOLEAN", {"default": True}),
                "timeout_seconds": ("INT", {"default": 180, "min": 30, "max": 900}),
            },
            "optional": {
                "pasted_callback_url": ("STRING", {"default": "",
                    "tooltip": "Fallback: paste the localhost address the browser ended on, then run "
                               "with action 'finish with pasted URL'."}),
            },
        }

    RETURN_TYPES = ("STRING", "BOOLEAN")
    RETURN_NAMES = ("status", "signed_in")
    FUNCTION = "run"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Sign in to Mozart's MCP server with your Mozart account. These nodes spend your "
                   "Mozart plan credits (Creator plan or higher), not API credits.")

    @classmethod
    def IS_CHANGED(cls, **_):
        return float("nan")

    def run(self, action: str, open_browser: bool, timeout_seconds: int, pasted_callback_url: str = ""):
        if action == "finish with pasted URL":
            oauth.finish_with_pasted(pasted_callback_url, p=P)
            reset_client()
            text = _status_text()
        elif action == "sign out":
            oauth.sign_out(P)
            reset_client()
            text = "Signed out of Mozart (MCP). Saved tokens were removed."
        elif action == "sign in" and _has_token():
            text = _status_text()
        elif action in ("sign in", "sign in again"):
            oauth.start_login(open_browser=open_browser, p=P).wait(timeout_seconds)
            reset_client()
            text = _status_text()
        else:
            text = _status_text()
        return {"ui": {"text": [text]}, "result": (text, oauth.status(P)["signed_in"])}


def _has_token() -> bool:
    try:
        oauth.access_token(p=P)
        return True
    except Exception:
        return False


class MozartMCPGenerate:
    """create_song through Mozart MCP, with the sliders only MCP offers. Spends plan credits."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "prompt": ("STRING", {"multiline": True,
                                      "default": "An upbeat synthwave song about driving at night"}),
                "instrumental": ("BOOLEAN", {"default": False}),
                "run_number": RUN_NUMBER_INPUT,
            },
            "optional": {
                "lyrics": ("STRING", {"multiline": True, "default": "",
                                      "tooltip": "Empty = Mozart writes them. Not allowed with instrumental."}),
                "title": ("STRING", {"default": ""}),
                "vocal_gender": (VOCALS, {"default": "auto", "tooltip": "Sung songs only."}),
                "prompt_strength": SLIDER,
                "lyrics_strength": SLIDER,
                "creative_variation": SLIDER,
                "dry_run": ("BOOLEAN", {"default": True,
                            "tooltip": "On: only ask Mozart for the price; nothing is made or charged. "
                                       "Turn off to make the songs."}),
                "max_wait_seconds": ("INT", {"default": 600, "min": 30, "max": 1800}),
                "signed_in": SIGNED_IN,
                "model": (["hans-2"], {"default": "hans-2",
                          "tooltip": "Mozart has one song model today. Mozart MCP Tool > list_models shows "
                                     "what your account offers."}),
            },
        }

    RETURN_TYPES = ("STRING", "STRING", "STRING", "STRING", "STRING")
    RETURN_NAMES = ("song_ids", "song_id_1", "song_id_2", "job_id", "raw_json")
    FUNCTION = "run"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = ("Makes songs with Mozart's create_song over MCP (plan credits). Dry run is on by default. "
                   "Same inputs + same run_number return the same job without a new charge.")

    def run(self, prompt: str, instrumental: bool, run_number: int, lyrics: str = "", title: str = "",
            vocal_gender: str = "auto", prompt_strength: float = -1.0, lyrics_strength: float = -1.0,
            creative_variation: float = -1.0, dry_run: bool = True, max_wait_seconds: int = 600,
            signed_in: bool | None = None, model: str = "hans-2"):
        prompt, lyrics, title = _clean(prompt), _clean(lyrics), _clean(title)
        if not prompt:
            raise MCPError("Write a prompt.")
        if lyrics and instrumental:
            raise MCPError("Lyrics and instrumental can't be combined. Clear one of them.")
        args: dict[str, Any] = {"prompt": prompt[:10000]}
        if model:
            args["model"] = model
        if instrumental:
            args["instrumental"] = True
        if lyrics:
            args["lyrics"] = lyrics[:3000]
        if title:
            args["title"] = title[:200]
        if vocal_gender != "auto" and not instrumental:
            args["vocal_gender"] = vocal_gender
        for name, value in (("prompt_strength", prompt_strength), ("creative_variation", creative_variation),
                            ("lyrics_strength", None if instrumental else lyrics_strength)):
            if value is not None and value >= 0:
                args[name] = round(float(value), 3)
        c = client()
        sent, dropped = fit_args("create_song", args, c)
        note = f"Mozart's create_song doesn't take {', '.join(dropped)}, so it was left out." if dropped else ""
        if dry_run:
            return self._dry_run(c, sent, note)
        key = key_name("create_song", c)
        if key:
            sent[key] = idempotency_key({"tool": "create_song", **sent}, run_number)
        else:
            note = (note + " " if note else "") + ("Mozart's create_song takes no idempotency key here, "
                                                   "so a re-run may charge again.")
        res = c.call_tool("create_song", sent)
        job_id = job_id_of(res)
        if job_id and status_of(res) not in DONE:
            res = wait_job(c, job_id, max_wait_seconds)
        ids = song_ids_of(res)
        if not ids:
            raise MCPError(f"Mozart didn't return song ids: {(_text(res) or json.dumps(res))[:400]}")
        lines = [f"Mozart MCP: {len(ids)} song(s) ready, job {job_id or '?'}", *ids]
        if note:
            lines.append(note)
        text = "\n".join(lines)
        raw = json.dumps(res, indent=2, ensure_ascii=False)
        return {"ui": {"text": [text]},
                "result": (",".join(ids), ids[0], ids[1] if len(ids) > 1 else ids[0], job_id or "", raw)}

    def _dry_run(self, c: MCPClient, sent: dict[str, Any], note: str):
        if "dry_run" in (props("create_song", c) or {}):
            res = c.call_tool("create_song", {**sent, "dry_run": True})
        else:
            p = props("estimate_cost", c) or {}
            args: dict[str, Any] = {}
            if "tool" in p:
                args = {"tool": "create_song", **({"arguments": sent} if "arguments" in p else {})}
            elif "operation" in p:
                args = {"operation": "songs.create", **({"model": sent["model"]} if "model" in p and "model" in sent else {})}
            res = c.call_tool("estimate_cost", args)
        price = price_of(res)
        balance = None
        try:
            bal = c.call_tool("get_credit_balance", {})
            balance = bal.get("available", bal.get("balance"))
            if price is None:
                price = next((o.get("credits") for o in bal.get("operation_credits") or []
                              if isinstance(o, dict) and o.get("operation") == "songs.create"), None)
        except Exception as exc:  # noqa: BLE001 - the price text is a convenience
            print(f"[Mozart] MCP dry run: could not read the balance ({exc})")
        cost = f"{price:g} credits" if isinstance(price, (int, float)) else "an unknown number of credits"
        left = (f" Balance {balance:g} -> {balance - price:g}."
                if isinstance(balance, (int, float)) and isinstance(price, (int, float)) else "")
        lines = [f"Dry run: create_song costs {cost} (2 songs).{left} Nothing was made. "
                 "Turn dry_run off to make the songs."]
        if _text(res):
            lines.append(_text(res)[:600])
        if note:
            lines.append(note)
        text = "\n".join(lines)
        skip = skip_output()
        return {"ui": {"text": [text]},
                "result": (skip, skip, skip, skip, json.dumps(res, indent=2, ensure_ascii=False))}


class MozartMCPLoadAudio:
    """Load a finished Mozart song as AUDIO via MCP get_download_link. Free."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "song_id": ("STRING", {"forceInput": True}),
                "format": (["mp3", "wav"], {"default": "mp3"}),
            },
            "optional": {
                "song": ("INT", {"default": 1, "min": 1, "max": 24,
                                 "tooltip": "Which song when song_id holds several ids."}),
                "save_file": ("BOOLEAN", {"default": True}),
            },
        }

    RETURN_TYPES = ("AUDIO", "STRING")
    RETURN_NAMES = ("audio", "song_id")
    FUNCTION = "run"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True

    def run(self, song_id: str, format: str, song: int = 1, save_file: bool = True):
        ids = [s.strip() for s in re.split(r"[,\s]+", song_id or "") if s.strip()]
        if not ids:
            raise MCPError("No song id. Connect song_ids from Mozart MCP Generate.")
        sid = ids[min(max(int(song), 1), len(ids)) - 1]
        c = client()
        p = props("get_download_link", c) or {}
        args: dict[str, Any] = {"song_id" if ("song_id" in p or not p) else "id": sid}
        if "format" in p or not p:
            args["format"] = format
        res = c.call_tool("get_download_link", args)
        url = next((d.get("url") for d in _walk(res) if isinstance(d.get("url"), str)), None)
        if not url:
            m = re.search(r"https://\S+", _text(res))
            url = m.group(0).rstrip(").,'\"") if m else None
        if not url:
            raise MCPError(f"Mozart gave no download link: {(_text(res) or json.dumps(res))[:300]}")
        data = fetch_bytes(url)
        ui: dict[str, Any] = {"text": [f"Loaded {sid} ({format})"]}
        if save_file:
            ui["audio"] = [save_to_output(data, "mozart_mcp", sid, format, int(song), subfolder=SUBFOLDER)]
        return {"ui": ui, "result": (decode_audio(data), sid)}


class MozartMCPTool:
    """Call one of Mozart's free MCP tools, or list all tools with their inputs."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "tool": (["list tools", *FREE_TOOLS], {"default": "list tools"}),
                "arguments_json": ("STRING", {"multiline": True, "default": "{}"}),
            },
            "optional": {"signed_in": SIGNED_IN},
        }

    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("text", "raw_json")
    FUNCTION = "run"
    CATEGORY = CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = "Free Mozart MCP tools only. 'list tools' shows every tool and its inputs."

    def run(self, tool: str, arguments_json: str = "{}", signed_in: bool | None = None):
        c = client()
        if tool == "list tools":
            s = schemas(c)
            lines = [f"{name}({', '.join((sch.get('properties') or {}).keys())})" for name, sch in sorted(s.items())]
            text = "\n".join(lines) or "Mozart listed no tools."
            return {"ui": {"text": [text]}, "result": (text, json.dumps(s, indent=2))}
        if tool not in FREE_TOOLS:
            raise MCPError(f"'{tool}' is not one of the free tools this node may call.")
        try:
            args = json.loads(arguments_json or "{}")
        except ValueError as exc:
            raise MCPError(f"arguments_json is not valid JSON: {exc}") from None
        if not isinstance(args, dict):
            raise MCPError("arguments_json must be a JSON object, like {\"song_id\": \"...\"}.")
        res = c.call_tool(tool, args)
        raw = json.dumps(res, indent=2, ensure_ascii=False)
        text = _text(res) or raw
        return {"ui": {"text": [text[:4000]]}, "result": (text, raw)}


NODE_CLASS_MAPPINGS = {
    "MozartMCPSignIn": MozartMCPSignIn,
    "MozartMCPGenerate": MozartMCPGenerate,
    "MozartMCPLoadAudio": MozartMCPLoadAudio,
    "MozartMCPTool": MozartMCPTool,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "MozartMCPSignIn": "Mozart Sign In (MCP)",
    "MozartMCPGenerate": "Mozart MCP Generate",
    "MozartMCPLoadAudio": "Mozart MCP Load Audio",
    "MozartMCPTool": "Mozart MCP Tool",
}
