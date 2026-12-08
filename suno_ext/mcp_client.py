"""Minimal MCP client over Streamable HTTP (JSON-RPC 2.0).

Only what the nodes need: initialize, tools/list (with paging) and
tools/call. Handles JSON and SSE responses, the Mcp-Session-Id header,
automatic token refresh on 401, and re-initialising an expired session.
"""

from __future__ import annotations

import itertools
import json
import threading
import time
from typing import Any, Callable

import requests

from . import oauth

PROTOCOL_VERSION = "2025-11-25"
CLIENT_INFO = {"name": "comfyui-suno-extension", "version": "0.4.0"}
DEFAULT_TIMEOUT = (10, 120)


class MCPError(RuntimeError):
    """Error from the MCP server or transport; message is safe to show."""


class ToolError(MCPError):
    """The tool ran but reported isError=true."""

    def __init__(self, message: str, reason: str | None = None):
        super().__init__(message)
        self.reason = reason


class RateLimited(ToolError):
    """Suno asked us to slow down; retry_after is in seconds."""

    def __init__(self, message: str, retry_after: float):
        super().__init__(message, reason="rate_limited")
        self.retry_after = retry_after


class NotReady(RateLimited):
    """A source song is still finishing on suno.com; the same call works a moment later."""


class Transient(MCPError):
    """Timeout, lost connection, HTTP 5xx or a garbled reply: Suno may or may not have run the call."""


# Tools that only read, so repeating them is always safe. Tools that spend credits are
# repeated only when their arguments carry an idempotency_key (Suno then replays the first result).
READ_ONLY_TOOLS = {
    "account-me", "account-usage", "audio-retrieve", "audio-wait", "audio-stems-retrieve",
    "audio-analysis", "audio-lyrics-alignment", "audio-listen-wait", "library-list", "library-search",
    "library-liked", "voices-list", "custom-models-list", "workspaces-list", "playlists-list",
    "playlists-list-clips", "albums-list", "albums-list-clips", "characters-list", "visuals-library",
    "visuals-models", "visuals-wait", "sequence-get", "sequence-list",
    # Mozart MCP
    "whoami", "get_limits", "list_models", "get_credit_balance", "estimate_cost", "list_songs",
    "get_song", "get_job", "get_waveform", "get_download_link",
}

# Not read-only, but Suno answers a repeat with the same result and charges once.
REPEAT_SAFE_TOOLS = {"audio-midi", "midi-upload-complete"}

# Suno's refusal reasons (from the tools' descriptions), in words a user can act on.
REFUSALS = {
    "quota_exhausted": "Not enough Suno credits for this. Check Suno Account, or get more on suno.com.",
    "insufficient_credits": "Not enough Suno credits for this. Check Suno Account, or get more on suno.com.",
    "plan_required": "Your Suno plan doesn't include this. It needs a higher plan on suno.com.",
    "feature_not_on_plan": "Your Suno plan doesn't include this feature.",
    "no_permission": "Suno doesn't allow this for your account or for this song.",
    "forbidden": "Suno doesn't allow this for your account or for this song.",
    "daily_limit_exceeded": "Suno's daily limit for this is used up. It resets at midnight UTC.",
    "quota_exceeded": "Suno's daily limit for this is used up. It resets at midnight UTC.",
    "user_principal_required": "This needs a suno.com sign-in (Suno Sign In node).",
    "invalid_asset": "Suno can't find that song, or it failed to generate.",
    "not_found": "Suno can't find that song, or it failed to generate.",
}
RATE_REASONS = ("rate_limited", "concurrency_limit_exceeded")
TRANSIENT_WAITS = (2.0, 5.0, 10.0)


def _retry_after_header(res: Any) -> float:
    try:
        return max(1.0, float((res.headers or {}).get("Retry-After")))
    except (TypeError, ValueError):
        return 2.0


def _parse_sse(text: str, want_id: int) -> dict[str, Any] | None:
    """Return the JSON-RPC message with id == want_id from an SSE body."""
    found = None
    for block in text.replace("\r\n", "\n").split("\n\n"):
        data_lines = [ln[5:].lstrip() for ln in block.split("\n") if ln.startswith("data:")]
        if not data_lines:
            continue
        try:
            msg = json.loads("\n".join(data_lines))
        except ValueError:
            continue
        msgs = msg if isinstance(msg, list) else [msg]
        for m in msgs:
            if isinstance(m, dict) and m.get("id") == want_id and ("result" in m or "error" in m):
                found = m
    return found


def parse_leading_json(text: str) -> Any:
    """Parse JSON at the start of text, ignoring any prose after it.

    Suno's tools answer with a JSON object followed by a human-readable note.
    """
    text = (text or "").lstrip()
    if not text or text[0] not in "{[":
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(text)
        return value
    except ValueError:
        return None


class MCPClient:
    def __init__(
        self,
        url: str | None = None,
        token_provider: Callable[..., str] | None = None,
        session: requests.Session | None = None,
        timeout: tuple[float, float] = DEFAULT_TIMEOUT,
        provider: oauth.Provider = oauth.SUNO,
    ) -> None:
        self.provider = provider
        self.name = provider.name
        self.url = url or provider.mcp_url
        if token_provider is None:
            def token_provider(force_refresh: bool = False) -> str:
                return oauth.access_token(force_refresh=force_refresh, p=provider)
        self._token_provider = token_provider
        self.http = session or requests.Session()
        self.timeout = timeout
        self.session_id: str | None = None
        self.protocol_version: str = PROTOCOL_VERSION
        self.server_info: dict[str, Any] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()
        self._initialized = False
        self._sleep: Callable[[float], None] = time.sleep

    # ------------------------------------------------------------ transport

    def _headers(self, token: str) -> dict[str, str]:
        h = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self._initialized:
            h["MCP-Protocol-Version"] = self.protocol_version
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        return h

    def _post(self, payload: dict[str, Any], token: str) -> requests.Response:
        try:
            return self.http.post(self.url, json=payload, headers=self._headers(token), timeout=self.timeout)
        except requests.RequestException as exc:
            raise Transient(f"Could not reach {self.name} ({type(exc).__name__}).") from None

    def _send(self, method: str, params: dict[str, Any] | None = None, *, notify: bool = False,
              _retry: bool = True) -> dict[str, Any] | None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        msg_id = None
        if not notify:
            msg_id = next(self._ids)
            payload["id"] = msg_id

        res = self._post(payload, self._token_provider())
        if res.status_code == 401 and _retry:
            res = self._post(payload, self._token_provider(force_refresh=True))
        if res.status_code == 404 and self.session_id and _retry and method != "initialize":
            # Session expired: start a new one and replay once.
            self.session_id = None
            self._initialized = False
            self._initialize()
            return self._send(method, params, notify=notify, _retry=False)
        if res.status_code == 401:
            raise oauth.AuthError(f"{self.name} rejected the sign-in. Run the '{self.provider.sign_in_node}' node again.")
        if res.status_code == 403:
            raise MCPError(f"{self.name} refused this action (HTTP 403). Your plan or sign-in may lack the needed permission.")
        if res.status_code == 429:
            raise RateLimited(f"{self.name} is rate limiting {method} (HTTP 429).", _retry_after_header(res))
        if res.status_code >= 500:
            raise Transient(f"{self.name} returned HTTP {res.status_code} for {method}.")
        if notify:
            if res.status_code not in (200, 202, 204):
                raise MCPError(f"{self.name} returned HTTP {res.status_code} for {method}.")
            return None
        if not 200 <= res.status_code < 300:
            raise MCPError(f"{self.name} returned HTTP {res.status_code} for {method}.")

        sid = res.headers.get("Mcp-Session-Id")
        if sid:
            self.session_id = sid

        ctype = res.headers.get("Content-Type", "")
        if "text/event-stream" in ctype:
            msg = _parse_sse(res.text, msg_id)
        else:
            try:
                msg = res.json()
            except ValueError:
                msg = None
            if isinstance(msg, list):
                msg = next((m for m in msg if isinstance(m, dict) and m.get("id") == msg_id), None)
        if not isinstance(msg, dict):
            raise Transient(f"{self.name} sent an unreadable reply to {method}.")
        if "error" in msg:
            err = msg["error"] or {}
            raise MCPError(f"{self.name} error {err.get('code', '')}: {err.get('message', 'unknown error')}".strip())
        return msg.get("result") or {}

    # ------------------------------------------------------------ protocol

    def _initialize(self) -> None:
        result = self._send("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": CLIENT_INFO,
        }) or {}
        self.protocol_version = result.get("protocolVersion") or PROTOCOL_VERSION
        self.server_info = result.get("serverInfo") or {}
        self._initialized = True
        self._send("notifications/initialized", notify=True)

    def ensure_initialized(self) -> None:
        with self._lock:
            if not self._initialized:
                self._initialize()

    def list_tools(self) -> list[dict[str, Any]]:
        self.ensure_initialized()
        tools: list[dict[str, Any]] = []
        cursor = None
        for _ in range(50):
            params = {"cursor": cursor} if cursor else {}
            result = self._send("tools/list", params) or {}
            tools.extend(result.get("tools") or [])
            cursor = result.get("nextCursor")
            if not cursor:
                break
        return tools

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None,
                  max_rate_retries: int = 5, max_not_ready_wait: float = 60.0) -> dict[str, Any]:
        """Call a tool, waiting and retrying when the server says it is rate limited, that a
        source song is still finishing (`not_ready`), or when the call failed on the way
        (timeout, 5xx). Retries send the same arguments, idempotency key included, so they
        can't be charged twice; a paid tool without a key is never repeated after a timeout."""
        attempt, waited, transient = 0, 0.0, 0
        safe = name in READ_ONLY_TOOLS or name in REPEAT_SAFE_TOOLS or bool((arguments or {}).get("idempotency_key"))
        while True:
            try:
                return self._call_tool_once(name, arguments)
            except NotReady as exc:
                if waited >= max_not_ready_wait:
                    raise
                pause = min(max(exc.retry_after, 1.0), 10.0, max_not_ready_wait - waited)
                waited += pause
                print(f"[{self.name}] {name}: source song still finishing, retrying in {pause:g} s")
                self._sleep(pause)
            except RateLimited as exc:
                if attempt >= max_rate_retries:
                    raise
                attempt += 1
                pause = min(max(exc.retry_after, 1.0), 30.0)
                print(f"[{self.name}] {name}: rate limited, retrying in {pause:g} s")
                self._sleep(pause)
            except Transient as exc:
                if not safe or transient >= len(TRANSIENT_WAITS):
                    if (arguments or {}).get("idempotency_key") and name not in READ_ONLY_TOOLS:
                        raise Transient(
                            f"{exc} {self.name} may already have started this. Queue it again with the same "
                            f"inputs and run_number: {self.name} then returns the first result without a new "
                            "charge (for 24 hours).") from None
                    raise
                pause = TRANSIENT_WAITS[transient]
                transient += 1
                print(f"[{self.name}] {name}: {exc} Retrying in {pause:g} s with the same arguments")
                self._sleep(pause)

    def _call_tool_once(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Call a tool and return its result payload.

        Returns ``structuredContent`` when present, else the JSON parsed from
        the first text content block, else ``{"text": ...}``.
        Raises ToolError when the tool reports isError.
        """
        self.ensure_initialized()
        result = self._send("tools/call", {"name": name, "arguments": arguments or {}}) or {}
        texts = [c.get("text", "") for c in result.get("content") or [] if c.get("type") == "text"]
        if result.get("isError"):
            err = parse_leading_json("\n".join(texts))
            if isinstance(err, dict):
                reasons = (err.get("reason"), err.get("code"))
                if "not_ready" in reasons:
                    raise NotReady(f"{self.name} tool '{name}' is not ready: {err.get('error', '')}",
                                   float(err.get("retry_after_seconds") or 2))
                if any(r in RATE_REASONS for r in reasons):
                    raise RateLimited(f"{self.name} tool '{name}' is rate limited: {err.get('error', '')}",
                                      float(err.get("retry_after_seconds") or 2))
                friendly = next((REFUSALS[r] for r in reasons if r in REFUSALS), None) if self.provider is oauth.SUNO else None
                if friendly:
                    detail = str(err.get("error") or err.get("message") or "").strip()
                    raise ToolError(f"{self.name} {name}: {friendly}" + (f" ({self.name} says: {detail[:200]})" if detail else ""),
                                    reason=next(r for r in reasons if r in REFUSALS))
            raise ToolError(f"{self.name} tool '{name}' failed: {' '.join(texts)[:500] or 'no details'}")
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured
        joined = "\n".join(texts)
        parsed = parse_leading_json(joined)
        if isinstance(parsed, dict):
            parsed.setdefault("_text", joined)
            return parsed
        if parsed is not None:
            return {"items": parsed, "_text": joined}
        return {"text": joined}


_shared: MCPClient | None = None
_shared_lock = threading.Lock()


def shared_client() -> MCPClient:
    """One client (and MCP session) per ComfyUI process."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = MCPClient()
        return _shared


def reset_shared_client() -> None:
    global _shared
    with _shared_lock:
        _shared = None
