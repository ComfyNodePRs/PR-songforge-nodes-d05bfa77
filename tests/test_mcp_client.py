import json

import pytest

from suno_ext import oauth
from suno_ext.mcp_client import MCPClient, MCPError, ToolError, _parse_sse
from suno_ext.nodes import summarize_account, tools_markdown
from fakes import FakeResponse

URL = "https://mcp.example/mcp"


class ScriptedServer:
    """Fake MCP server: callable used as FakeHTTP-like session."""

    def __init__(self, sse=False):
        self.sse = sse
        self.calls = []
        self.fail_401_once = False
        self.expire_session_once = False
        self.tools = {
            "account-me": {"structuredContent": {"display_name": "kenneth"}, "content": []},
            "account-usage": {"content": [{"type": "text", "text": json.dumps(
                {"credits_left": 420, "plan": {"name": "Pro"}, "models": ["v5", "v5.5"]})}]},
            "boom": {"isError": True, "content": [{"type": "text", "text": "not allowed"}]},
        }

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append((json, dict(headers)))
        if self.fail_401_once:
            self.fail_401_once = False
            return FakeResponse(401, {})
        method = json["method"]
        if method != "initialize" and headers.get("Mcp-Session-Id") != "S1":
            return FakeResponse(400, {})
        if self.expire_session_once and method == "tools/call":
            self.expire_session_once = False
            return FakeResponse(404, {})
        if method == "notifications/initialized":
            return FakeResponse(202, None, text="")
        if method == "initialize":
            result = {"protocolVersion": "2025-11-25", "serverInfo": {"name": "suno", "version": "1"}}
        elif method == "tools/list":
            if json["params"].get("cursor") == "p2":
                result = {"tools": [{"name": "b", "inputSchema": {}}]}
            else:
                result = {"tools": [{"name": "a", "inputSchema": {"type": "object"}}], "nextCursor": "p2"}
        elif method == "tools/call":
            result = self.tools[json["params"]["name"]]
        msg = {"jsonrpc": "2.0", "id": json["id"], "result": result}
        hdrs = {"Mcp-Session-Id": "S1"}
        if self.sse:
            hdrs["Content-Type"] = "text/event-stream"
            text = 'event: message\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\n\n' \
                   f"event: message\ndata: {__import__('json').dumps(msg)}\n\n"
            return FakeResponse(200, None, hdrs, text=text)
        hdrs["Content-Type"] = "application/json"
        return FakeResponse(200, msg, hdrs)


def make(server, tokens=None):
    calls = []

    def provider(force_refresh=False):
        calls.append(force_refresh)
        return "T2" if force_refresh else "T1"

    return MCPClient(URL, token_provider=provider, session=server), calls


@pytest.mark.parametrize("sse", [False, True])
def test_handshake_and_call(sse):
    srv = ScriptedServer(sse=sse)
    c, _ = make(srv)
    assert c.call_tool("account-me") == {"display_name": "kenneth"}
    methods = [m["method"] for m, _ in srv.calls]
    assert methods == ["initialize", "notifications/initialized", "tools/call"]
    init_hdrs = srv.calls[0][1]
    assert "MCP-Protocol-Version" not in init_hdrs
    assert srv.calls[2][1]["MCP-Protocol-Version"] == "2025-11-25"
    assert srv.calls[2][1]["Authorization"] == "Bearer T1"


def test_text_json_and_errors():
    c, _ = make(ScriptedServer())
    assert c.call_tool("account-usage")["credits_left"] == 420
    with pytest.raises(ToolError, match="not allowed"):
        c.call_tool("boom")


def test_paging():
    c, _ = make(ScriptedServer())
    assert [t["name"] for t in c.list_tools()] == ["a", "b"]


def test_401_triggers_refresh():
    srv = ScriptedServer()
    c, calls = make(srv)
    c.ensure_initialized()
    srv.fail_401_once = True
    c.call_tool("account-me")
    assert True in calls
    assert srv.calls[-1][1]["Authorization"] == "Bearer T2"


def test_expired_session_reinitializes():
    srv = ScriptedServer()
    c, _ = make(srv)
    c.ensure_initialized()
    srv.expire_session_once = True
    assert c.call_tool("account-me")["display_name"] == "kenneth"
    assert [m["method"] for m, _ in srv.calls].count("initialize") == 2


def test_persistent_401_is_auth_error():
    class Always401:
        def post(self, *a, **k):
            return FakeResponse(401, {})
    c, _ = make(Always401())
    with pytest.raises(oauth.AuthError):
        c.call_tool("x")


def test_parse_sse_picks_matching_id():
    text = 'data: {"jsonrpc":"2.0","id":1,"result":{"a":1}}\n\ndata: {"jsonrpc":"2.0","id":2,"result":{"b":2}}\n\n'
    assert _parse_sse(text, 2)["result"] == {"b": 2}


def test_summaries():
    s = summarize_account({"account-me": {"display_name": "kenneth"},
                           "account-usage": {"credits_left": 420, "plan": {"name": "Pro"}, "models": ["v5"]}})
    assert "kenneth" in s and "420" in s and "Pro" in s and "v5" in s
    assert "Usage: nope" in summarize_account({"account-me": {}, "account-usage": {"error": "nope"}})
    md = tools_markdown([{"name": "x", "description": "d", "inputSchema": {"type": "object"}}], {"name": "suno"}, "p")
    assert "## `x`" in md and '"type": "object"' in md


def test_parse_leading_json_with_trailing_note():
    from suno_ext.mcp_client import parse_leading_json
    text = '{"clip_ids":["a","b"],"status":"submitted"}\nThis made 2 songs, one per id: a, b'
    assert parse_leading_json(text)["clip_ids"] == ["a", "b"]
    assert parse_leading_json("plain words") is None


def test_call_tool_handles_json_plus_prose():
    srv = ScriptedServer()
    srv.tools["audio-create"] = {"content": [{"type": "text", "text":
        '{"clip_ids":["x","y"],"id":"x","status":"submitted"}\nThis made 2 songs.'}]}
    c, _ = make(srv)
    assert c.call_tool("audio-create")["clip_ids"] == ["x", "y"]


def test_rate_limited_call_is_retried():
    from suno_ext.mcp_client import RateLimited
    srv = ScriptedServer()
    limited = {"isError": True, "content": [{"type": "text", "text":
        '{"code":"rate_limited","error":"Woah","retry_after_seconds":1}'}]}
    ok = {"content": [{"type": "text", "text": '{"url":"https://x/a.mp3"}'}]}
    seq = [limited, limited, ok]
    orig = srv.post
    def post(url, json=None, headers=None, timeout=None):
        if json["method"] == "tools/call":
            srv.tools["audio-download"] = seq.pop(0)
        return orig(url, json=json, headers=headers, timeout=timeout)
    srv.post = post
    c, _ = make(srv)
    slept = []
    c._sleep = slept.append
    assert c.call_tool("audio-download")["url"] == "https://x/a.mp3"
    assert slept == [1.0, 1.0]
    seq[:] = [limited] * 3
    with pytest.raises(RateLimited):
        c.call_tool("audio-download", max_rate_retries=2)


def test_not_ready_is_retried_with_same_arguments():
    from suno_ext.mcp_client import NotReady
    srv = ScriptedServer()
    # Live reply from audio-stems-create right after audio-wait said "complete" (2026-12-08)
    not_ready = {"isError": True, "content": [{"type": "text", "text":
        '{"code":"not_ready","error":"a source song is still finishing on suno.com, please retry",'
        '"retry_after_seconds":2}'}]}
    ok = {"content": [{"type": "text", "text": '{"id":"g1","status":"pending"}\n\nSplitting.'}]}
    seq = [not_ready, not_ready, ok]
    sent = []
    orig = srv.post
    def post(url, json=None, headers=None, timeout=None):
        if json["method"] == "tools/call":
            sent.append(json["params"]["arguments"])
            srv.tools["audio-stems-create"] = seq.pop(0)
        return orig(url, json=json, headers=headers, timeout=timeout)
    srv.post = post
    c, _ = make(srv)
    slept = []
    c._sleep = slept.append
    args = {"id": "s1", "mode": "two", "idempotency_key": "k1"}
    assert c.call_tool("audio-stems-create", args)["id"] == "g1"
    assert slept == [2.0, 2.0] and sent == [args] * 3
    seq[:] = [not_ready] * 10
    slept.clear()
    with pytest.raises(NotReady, match="still finishing"):
        c.call_tool("audio-stems-create", args, max_not_ready_wait=5)
    assert sum(slept) == 5


def _scripted_call(srv, name, replies, sent):
    """Make srv answer tools/call for `name` from `replies` (dicts, or FakeResponses sent as-is)."""
    orig = srv.post

    def post(url, json=None, headers=None, timeout=None):
        if json["method"] == "tools/call":
            sent.append(json["params"]["arguments"])
            r = replies.pop(0)
            if isinstance(r, Exception):
                raise r
            if isinstance(r, FakeResponse):
                return r
            srv.tools[name] = r
        return orig(url, json=json, headers=headers, timeout=timeout)
    srv.post = post


def test_timeout_and_5xx_retried_with_same_key():
    import requests
    srv = ScriptedServer()
    ok = {"content": [{"type": "text", "text": '{"clip_ids":["a","b"]}'}]}
    sent = []
    _scripted_call(srv, "audio-create", [requests.ReadTimeout(), FakeResponse(502, {}), ok], sent)
    c, _ = make(srv)
    slept = []
    c._sleep = slept.append
    args = {"description": "x", "idempotency_key": "k1"}
    assert c.call_tool("audio-create", args)["clip_ids"] == ["a", "b"]
    assert sent == [args] * 3 and slept == [2.0, 5.0]


def test_paid_call_without_key_is_not_repeated():
    import requests
    from suno_ext.mcp_client import Transient
    srv = ScriptedServer()
    sent = []
    _scripted_call(srv, "audio-download", [requests.ReadTimeout()], sent)
    c, _ = make(srv)
    c._sleep = lambda s: None
    with pytest.raises(Transient):
        c.call_tool("audio-download", {"id": "x", "confirm": True})
    assert len(sent) == 1


def test_gives_up_with_replay_hint():
    from suno_ext.mcp_client import Transient
    srv = ScriptedServer()
    sent = []
    _scripted_call(srv, "audio-create", [FakeResponse(503, {})] * 4, sent)
    c, _ = make(srv)
    c._sleep = lambda s: None
    with pytest.raises(Transient, match="same inputs and run_number"):
        c.call_tool("audio-create", {"description": "x", "idempotency_key": "k1"})
    assert len(sent) == 4


def test_http_429_is_rate_limited():
    srv = ScriptedServer()
    ok = {"content": [{"type": "text", "text": '{"url":"https://x/a.mp3"}'}]}
    sent = []
    _scripted_call(srv, "audio-retrieve", [FakeResponse(429, {}, {"Retry-After": "3"}), ok], sent)
    c, _ = make(srv)
    slept = []
    c._sleep = slept.append
    assert c.call_tool("audio-retrieve", {"id": "x"})["url"] == "https://x/a.mp3"
    assert slept == [3.0]


def test_refusal_reasons_become_plain_messages():
    srv = ScriptedServer()
    srv.tools["audio-midi"] = {"isError": True, "content": [{"type": "text", "text":
        '{"error":"Studio is on Premier","code":"feature_not_on_plan","reason":"plan_required"}'}]}
    srv.tools["audio-create"] = {"isError": True, "content": [{"type": "text", "text":
        '{"error":"out of credits","code":"insufficient_credits","reason":"quota_exhausted"}'}]}
    c, _ = make(srv)
    with pytest.raises(ToolError, match="higher plan") as e:
        c.call_tool("audio-midi", {"id": "x"})
    assert e.value.reason == "plan_required"
    with pytest.raises(ToolError, match="Not enough Suno credits"):
        c.call_tool("audio-create", {"idempotency_key": "k"})
