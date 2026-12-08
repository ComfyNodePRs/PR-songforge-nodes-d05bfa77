import pytest

from suno_ext import mozart_mcp as mm, oauth, storage
from suno_ext.mcp_client import MCPClient, MCPError

SCHEMAS = {
    "create_song": {"properties": {k: {} for k in (
        "prompt", "lyrics", "instrumental", "title", "model", "vocal_gender", "prompt_strength",
        "lyrics_strength", "creative_variation", "dry_run", "idempotency_key")}},
    "get_job": {"properties": {"job_ids": {}, "wait_seconds": {}, "until": {}}},
    "get_download_link": {"properties": {"song_id": {}, "format": {}}},
    "whoami": {"properties": {}},
}


class FakeMCP:
    def __init__(self, schemas=SCHEMAS, replies=None):
        self._schemas, self.calls = schemas, []
        self.replies = replies or {}

    def list_tools(self):
        return [{"name": n, "inputSchema": s} for n, s in self._schemas.items()]

    def call_tool(self, name, args):
        self.calls.append((name, dict(args)))
        r = self.replies.get(name, {})
        if isinstance(r, list):
            return r.pop(0)
        return r(args) if callable(r) else r


@pytest.fixture
def fake(monkeypatch):
    def make(**kw):
        f = FakeMCP(**kw)
        mm.reset_client()
        monkeypatch.setattr(mm, "client", lambda: f)
        return f
    yield make
    mm.reset_client()


def test_provider_files_are_separate():
    storage.update(oauth.MOZART.cred_file, tokens={"access_token": "m"})
    assert storage.load().get("tokens") is None
    assert oauth.status(oauth.MOZART)["credentials_file"].endswith("mozart_mcp.json")


def test_client_uses_provider_url_and_name():
    c = MCPClient(provider=oauth.MOZART)
    assert c.url == "https://api.mozartai.com/mcp" and c.name == "Mozart"


def test_generate_sends_only_known_args_with_key_and_waits(fake):
    f = fake(replies={
        "create_song": {"job": {"id": "j1", "status": "queued"}, "_text": "started"},
        "get_job": [{"job": {"id": "j1", "status": "running"}},
                    {"job": {"id": "j1", "status": "succeeded", "song_ids": ["a", "b"]}}],
    })
    out = mm.MozartMCPGenerate().run("synthwave", False, 1, vocal_gender="female",
                                     prompt_strength=0.7, dry_run=False, max_wait_seconds=60)
    name, args = f.calls[0]
    assert name == "create_song" and args["vocal_gender"] == "female" and args["prompt_strength"] == 0.7
    assert "lyrics_strength" not in args and args["idempotency_key"].startswith("comfyui-suno-")
    assert out["result"][:4] == ("a,b", "a", "b", "j1")
    # same inputs, same run_number -> same key
    f.replies["create_song"] = {"job": {"id": "j1", "status": "succeeded", "song_ids": ["a", "b"]}}
    mm.MozartMCPGenerate().run("synthwave", False, 1, vocal_gender="female", prompt_strength=0.7,
                               dry_run=False)
    assert f.calls[-1][1]["idempotency_key"] == args["idempotency_key"]


def test_generate_drops_args_the_schema_lacks(fake):
    schemas = dict(SCHEMAS, create_song={"properties": {"prompt": {}, "dry_run": {}}})
    f = fake(schemas=schemas, replies={"create_song": {"estimate": {"credits": 25}}})
    out = mm.MozartMCPGenerate().run("x", False, 1, vocal_gender="male", dry_run=True)
    assert f.calls[0] == ("create_song", {"prompt": "x", "dry_run": True})  # model dropped too
    text = out["ui"]["text"][0]
    assert "25 credits" in text and "vocal_gender" in text


def test_dry_run_is_default_and_spends_nothing(fake):
    f = fake(replies={"create_song": {"estimate": {"credits": 25}}})
    out = mm.MozartMCPGenerate().run("x", True, 1)
    assert f.calls[0][1]["dry_run"] is True and "idempotency_key" not in f.calls[0][1]
    assert "Nothing was made" in out["ui"]["text"][0]


def test_failed_job_raises(fake):
    fake(replies={"create_song": {"job": {"id": "j", "status": "queued"}},
                  "get_job": {"job": {"id": "j", "status": "failed", "error": "policy"}}})
    with pytest.raises(MCPError, match="policy"):
        mm.MozartMCPGenerate().run("x", False, 1, dry_run=False)


def test_lyrics_and_instrumental_refused(fake):
    fake()
    with pytest.raises(MCPError):
        mm.MozartMCPGenerate().run("x", True, 1, lyrics="la la")


def test_unknown_tool_is_clear(fake):
    fake(schemas={"whoami": {}})
    with pytest.raises(MCPError, match="no tool 'create_song'"):
        mm.MozartMCPGenerate().run("x", False, 1, dry_run=False)


def test_load_audio_finds_link_in_text(fake, monkeypatch):
    f = fake(replies={"get_download_link": {"_text": "Download: https://cdn.example/a.mp3 (1 h)"}})
    got = {}
    monkeypatch.setattr(mm, "fetch_bytes", lambda url: got.setdefault("url", url) and b"x")
    monkeypatch.setattr(mm, "decode_audio", lambda data: "AUDIO")
    out = mm.MozartMCPLoadAudio().run("a,b", "wav", song=2, save_file=False)
    assert f.calls == [("get_download_link", {"song_id": "b", "format": "wav"})]
    assert got["url"] == "https://cdn.example/a.mp3" and out["result"] == ("AUDIO", "b")


def test_tool_node_lists_and_refuses_paid(fake):
    fake(replies={"whoami": {"_text": "kenneth"}})
    assert "get_job(job_ids, wait_seconds, until)" in mm.MozartMCPTool().run("list tools")["result"][0]
    assert mm.MozartMCPTool().run("whoami", "{}")["result"][0] == "kenneth"
    with pytest.raises(MCPError):
        mm.MozartMCPTool().run("create_song", "{}")


def test_ids_from_nested_and_text():
    assert mm.song_ids_of({"job": {"outputs": [{"song_id": "s1"}, {"song_id": "s2"}]}}) == ["s1", "s2"]
    assert mm.job_id_of({"_text": "Started. job_id: abc123def"}) == "abc123def"


def test_dry_run_price_from_balance_operations(fake):
    fake(replies={"create_song": {"_text": "dry run ok"},
                  "get_credit_balance": {"available": 1292, "operation_credits": [
                      {"operation": "songs.create", "credits": 25, "per": "request"}]}})
    text = mm.MozartMCPGenerate().run("x", True, 1)["ui"]["text"][0]
    assert "costs 25 credits" in text and "1292 -> 1267" in text


def test_get_job_uses_live_schema(fake):
    f = fake(replies={"create_song": {"job": {"id": "j1", "status": "queued"}},
                      "get_job": {"jobs": [{"id": "j1", "status": "succeeded", "song_ids": ["a", "b"]}]}})
    mm.MozartMCPGenerate().run("x", False, 1, dry_run=False)
    assert f.calls[0][1]["model"] == "hans-2"
    assert f.calls[1] == ("get_job", {"job_ids": ["j1"], "wait_seconds": 8})
