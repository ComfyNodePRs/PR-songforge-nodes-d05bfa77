"""Extend, Full Song, Cover, Stems and Pick Stem against recorded-style Suno MCP replies.

The replies go through the real MCPClient: each tool answers the way Suno's MCP server
does, with a JSON object in a text block followed by a prose note (no structuredContent).
Clip shapes copy live audio-retrieve / library-list output (duration under `metadata`).
"""

import json

import pytest

from suno_ext import generate as g
from suno_ext import remix as r
from suno_ext.mcp_client import MCPClient
from fakes import FakeResponse

SRC = "4144bbb2-7489-4b9b-929a-30a15e5809e5"
SRC2 = "5a1e0c3d-1111-4b9b-929a-30a15e5809e5"
EXT1 = "910c0286-4caf-457b-b000-53c3e4934e8f"
EXT2 = "b1c945d9-eb09-4112-bade-48d4a280aa2f"
FULL = "0f5d7a8e-2222-4c3d-8e9f-0a1b2c3d4e5f"
GROUP = "7c1d2e3f-3333-4a5b-8c9d-0e1f2a3b4c5d"


def clip(cid, status="complete", duration=120.0, **meta):
    """A clip as audio-retrieve / audio-wait return it (live shape, trimmed)."""
    return {"id": cid, "status": status, "error": None, "title": "Ein sit ek úti",
            "song_url": f"https://suno.com/song/{cid}", "created_at": "2026-12-05T19:26:13Z",
            "metadata": {"duration": duration, "model": "v6", "type": "generate", **meta}}


def reply(obj, note="Shown to the user as a player."):
    return {"content": [{"type": "text", "text": json.dumps(obj) + "\n\n" + note}]}


class SunoServer:
    """Fake Suno MCP endpoint. `tools` maps a tool name to fn(args) -> reply object."""

    def __init__(self, tools):
        self.tools = tools
        self.calls = []  # (tool, args)
        self.charged = []  # idempotency keys that cost credits
        self._seen = {}

    def post(self, url, json=None, headers=None, timeout=None):
        import json as _j
        method = json["method"]
        if method == "notifications/initialized":
            return FakeResponse(202, None, text="")
        if method == "initialize":
            result = {"protocolVersion": "2025-11-25", "serverInfo": {"name": "Suno"}}
        else:
            name, args = json["params"]["name"], json["params"]["arguments"]
            self.calls.append((name, args))
            key = args.get("idempotency_key")
            if key and name in ("audio-extensions-create", "audio-covers-create", "audio-stems-create"):
                if key in self._seen:  # Suno replays the first result for the same key
                    assert self._seen[key][0] == _j.dumps(args, sort_keys=True), "key reused with other args"
                    result = self._seen[key][1]
                    return FakeResponse(200, {"jsonrpc": "2.0", "id": json["id"], "result": result},
                                        {"Content-Type": "application/json", "Mcp-Session-Id": "S"})
                self.charged.append(key)
            out = self.tools[name](args)
            result = out if "content" in out or "isError" in out else reply(out)
            if key:
                self._seen[key] = (_j.dumps(args, sort_keys=True), result)
        return FakeResponse(200, {"jsonrpc": "2.0", "id": json["id"], "result": result},
                            {"Content-Type": "application/json", "Mcp-Session-Id": "S"})

    def names(self):
        return [n for n, _ in self.calls]

    def last(self, name):
        return [a for n, a in self.calls if n == name][-1]


def wait_tool(clips):
    def _wait(args):
        ids = args.get("ids") or [args["id"]]
        found = [clips[i] for i in ids]
        return found[0] if len(found) == 1 else {**found[0], "clips": found}
    return _wait


@pytest.fixture
def suno(monkeypatch):
    def _make(tools):
        srv = SunoServer(tools)
        client = MCPClient("https://mcp.example/mcp", token_provider=lambda force_refresh=False: "T",
                           session=srv)
        monkeypatch.setattr(g, "shared_client", lambda: client)
        return srv
    return _make


# ------------------------------------------------------------------ Extend

def extend_tools(clips, **extra):
    return {"audio-wait": wait_tool(clips),
            "audio-extensions-create": lambda a: {"clip_ids": [EXT1, EXT2], "status": "queued"},
            **extra}


def test_extend_continues_from_end_using_metadata_duration(suno):
    srv = suno(extend_tools({SRC: clip(SRC, duration=80.0), SRC2: clip(SRC2)}))
    out = r.SunoExtend().run(f"{SRC},{SRC2}", 1, 0.0, 1, lyrics="", style="add a mellow piano solo")
    args = srv.last("audio-extensions-create")
    assert args["id"] == SRC and args["continue_at"] == 79.5
    assert args["style"] == "add a mellow piano solo"
    assert set(args) == {"id", "continue_at", "style", "idempotency_key"}  # schema has additionalProperties: false
    assert srv.last("audio-wait") == {"until": "complete", "id": SRC}
    clip_ids, first, second, raw = out["result"]
    assert (clip_ids, first, second) == (f"{EXT1},{EXT2}", EXT1, EXT2)
    assert "_text" in json.loads(raw)  # the prose note is kept, not parsed as data


def test_extend_rerun_reuses_key_and_is_not_charged_twice(suno):
    srv = suno(extend_tools({SRC: clip(SRC)}))
    a = r.SunoExtend().run(SRC, 1, 30.0, 7, instrumental="instrumental", weirdness=0.4, variety=2)
    b = r.SunoExtend().run(SRC, 1, 30.0, 7, instrumental="instrumental", weirdness=0.4, variety=2)
    assert a["result"][:3] == b["result"][:3]
    assert len(srv.charged) == 1
    assert srv.last("audio-extensions-create")["controls"] == {"weirdness": 0.4, "variety": 2}
    assert srv.last("audio-extensions-create")["instrumental"] is True
    r.SunoExtend().run(SRC, 1, 30.0, 8, instrumental="instrumental", weirdness=0.4, variety=2)
    assert len(srv.charged) == 2  # a new run_number is a new song


def test_extend_refuses_failed_source_and_bad_time_before_spending(suno):
    srv = suno(extend_tools({SRC: clip(SRC, status="error"), SRC2: clip(SRC2, duration=60.0)}))
    with pytest.raises(g.SunoError, match="failed on Suno"):
        r.SunoExtend().run(SRC, 1, 0.0, 1)
    with pytest.raises(g.SunoError, match="past the end"):
        r.SunoExtend().run(SRC2, 1, 75.0, 1)
    assert "audio-extensions-create" not in srv.names()


def test_extend_with_unknown_length_asks_for_continue_at(suno):
    c = clip(SRC)
    c["metadata"].pop("duration")
    suno(extend_tools({SRC: c}))
    with pytest.raises(g.SunoError, match="Set continue_at"):
        r.SunoExtend().run(SRC, 1, 0.0, 1)


def test_extend_tool_error_is_shown(suno):
    suno(extend_tools({SRC: clip(SRC)}, **{"audio-extensions-create": lambda a: {
        "isError": True, "content": [{"type": "text", "text": json.dumps(
            {"error": "Your plan does not include advanced controls", "code": "forbidden"})
            + "\n\nAsk the user to upgrade."}]}}))
    with pytest.raises(g.SunoError, match="advanced controls"):
        r.SunoExtend().run(SRC, 1, 10.0, 1, weirdness=0.5)


# ------------------------------------------------------------------ Full Song

def test_full_song_joins_the_picked_extension(suno):
    srv = suno({"audio-wait": wait_tool({EXT1: clip(EXT1), EXT2: clip(EXT2)}),
                "audio-full-song": lambda a: {**clip(FULL, status="queued", duration=None),
                                              "concat_clip_ids": [SRC, EXT2]}})
    out = r.SunoFullSong().run(f"{EXT1},{EXT2}", 2)
    args = srv.last("audio-full-song")
    assert args["id"] == EXT2 and args["idempotency_key"].startswith("comfyui-suno-")
    assert out["result"][0] == FULL
    again = r.SunoFullSong().run(f"{EXT1},{EXT2}", 2)
    assert srv.calls[-1][1]["idempotency_key"] == args["idempotency_key"]  # free + idempotent per chain
    assert again["result"][0] == FULL


def test_full_song_reply_without_id(suno):
    suno({"audio-wait": wait_tool({EXT1: clip(EXT1)}),
          "audio-full-song": lambda a: {"clip_ids": [FULL]}})
    assert r.SunoFullSong().run(EXT1, 1)["result"][0] == FULL
    assert r.joined_id({"clips": [{"id": FULL}]}) == FULL
    assert r.joined_id({"status": "queued"}) == ""


# ------------------------------------------------------------------ Cover

def test_cover_args_match_schema(suno):
    srv = suno({"audio-wait": wait_tool({SRC: clip(SRC)}),
                "audio-covers-create": lambda a: {"clip_ids": ["c1", "c2"]}})
    out = r.SunoCover().run(SRC, 1, "acoustic folk", 3, lyrics="la la", exclude="polka",
                            audio_influence=0.7, title="", duration_seconds=0)
    args = srv.last("audio-covers-create")
    assert set(args) == {"id", "style", "lyrics", "negative_style", "controls", "idempotency_key"}
    assert args["controls"] == {"audio_influence": 0.7}
    assert out["result"][0] == "c1,c2"
    with pytest.raises(g.SunoError, match="15-360"):
        r.SunoCover().run(SRC, 1, "folk", 3, duration_seconds=5)


def test_cover_and_extend_keys_never_collide(suno):
    srv = suno({"audio-wait": wait_tool({SRC: clip(SRC)}),
                "audio-covers-create": lambda a: {"clip_ids": ["c1", "c2"]},
                "audio-extensions-create": lambda a: {"clip_ids": [EXT1]}})
    r.SunoCover().run(SRC, 1, "folk", 1)
    r.SunoExtend().run(SRC, 1, 10.0, 1, style="folk")
    keys = [a["idempotency_key"] for n, a in srv.calls if "idempotency_key" in a]
    assert len(set(keys)) == 2


# ------------------------------------------------------------------ Stems

def stem(part, take, aid, **kw):
    return {"audio_id": aid, "stem": part, "take": take, "status": "complete", **kw}


GROUP_TWO = {"id": GROUP, "status": "complete", "mode": "two", "stems": [
    stem("vocals", 1, "v1"), stem("instrumental", 1, "i1"),
    stem("vocals", 2, "v2"), stem("instrumental", 2, "i2")]}


def stems_tools(retrieve_replies, create=None):
    replies = list(retrieve_replies)
    return {"audio-wait": wait_tool({SRC: clip(SRC)}),
            "audio-stems-create": lambda a: create or {"id": GROUP, "status": "pending", "mode": a["mode"]},
            "audio-stems-retrieve": lambda a: replies.pop(0)}


def test_stems_polls_until_done_then_picks(suno):
    srv = suno(stems_tools([{"id": GROUP, "status": "pending", "stems": []}, GROUP_TWO]))
    out = r.SunoStems().run(SRC, 1, "two", 1, 600, sleep=lambda s: None)
    stems_json, ids, summary = out["result"]
    assert set(srv.last("audio-stems-create")) == {"id", "mode", "idempotency_key"}
    assert srv.last("audio-stems-retrieve") == {"id": SRC, "group_id": GROUP}
    assert ids == "v1,i1,v2,i2" and "take 2 vocals: v2" in summary
    assert r.SunoPickStem().run(stems_json, "vocals", 2) == ("v2",)
    assert r.SunoPickStem().run(stems_json, "instrumental", 1) == ("i1",)


def test_stems_unknown_working_status_keeps_polling(suno):
    srv = suno(stems_tools([{"id": GROUP, "status": "running"}, GROUP_TWO],
                           create={"group_id": GROUP, "status": "queued"}))
    r.SunoStems().run(SRC, 1, "two", 1, 600, sleep=lambda s: None)
    assert srv.names().count("audio-stems-retrieve") == 2


def test_stems_rerun_replays_paid_split(suno):
    srv = suno(stems_tools([GROUP_TWO, GROUP_TWO], create=GROUP_TWO))
    r.SunoStems().run(SRC, 1, "twelve", 4, 600, sleep=lambda s: None)
    r.SunoStems().run(SRC, 1, "twelve", 4, 600, sleep=lambda s: None)
    assert len(srv.charged) == 1


def test_stems_partial_skips_failed_stems(suno):
    partial = {"id": GROUP, "status": "partial", "stems": [
        stem("vocals", 1, "v1", status="error", error="separation failed"), stem("instrumental", 1, "i1"),
        stem("vocals", 2, "v2"), stem("instrumental", 2, "i2")]}
    suno(stems_tools([], create=partial))
    out = r.SunoStems().run(SRC, 1, "two", 1, 600, sleep=lambda s: None)
    stems_json, ids, summary = out["result"]
    assert ids == "i1,v2,i2" and "(failed)" in summary
    with pytest.raises(g.SunoError, match="try the other take"):
        r.SunoPickStem().run(stems_json, "vocals", 1)
    assert r.SunoPickStem().run(stems_json, "vocals", 2) == ("v2",)


def test_stems_error_and_timeout(suno):
    suno(stems_tools([], create={"id": GROUP, "status": "error", "stems": []}))
    with pytest.raises(g.SunoError, match="Stem split failed"):
        r.SunoStems().run(SRC, 1, "two", 1, 600, sleep=lambda s: None)
    suno(stems_tools([{"id": GROUP, "status": "pending"}] * 3))
    with pytest.raises(g.SunoError, match="same run_number"):
        r.SunoStems().run(SRC, 1, "two", 1, 0, sleep=lambda s: None)


def test_stems_reply_without_group_id(suno):
    suno(stems_tools([], create={"status": "pending"}))
    with pytest.raises(g.SunoError, match="no stem group id"):
        r.SunoStems().run(SRC, 1, "two", 1, 600, sleep=lambda s: None)


# ------------------------------------------------------------------ Pick Stem shapes

@pytest.mark.parametrize("stems,part,take,want", [
    # takes numbered 0/1 instead of 1/2
    ([stem("vocals", 0, "a"), stem("vocals", 1, "b")], "vocals", 2, "b"),
    ([stem("vocals", 0, "a"), stem("vocals", 1, "b")], "vocals", 1, "a"),
    # part only in a suno.com-style title, with a generic `type`
    ([{"audio_id": "x", "type": "stem", "title": "Ein sit ek úti (Backing Vocals)", "take": 1},
      {"audio_id": "y", "type": "stem", "title": "Ein sit ek úti (Vocals)", "take": 1}], "vocals", 1, "y"),
    ([{"audio_id": "x", "type": "stem", "title": "Ein sit ek úti (Backing Vocals)", "take": 1}],
     "backing vocals", 1, "x"),
    # live 2026-12-08: stem titles follow "<song title> - <Part>"
    ([{"audio_id": "i", "title": "Neon City Midnight Ride - Instrumental", "take": 1},
      {"audio_id": "v", "title": "Neon City Midnight Ride - Vocals", "take": 1}], "vocals", 1, "v"),
    ([{"audio_id": "i", "title": "Neon City Midnight Ride - Instrumental", "take": 1}], "instrumental", 1, "i"),
    # other spellings
    ([{"audio_id": "k", "name": "Keys"}, {"audio_id": "f", "name": "FX"}], "keyboard", 1, "k"),
    ([{"audio_id": "k", "name": "Keys"}, {"audio_id": "f", "name": "FX"}], "fx", 1, "f"),
    ([{"audio_id": "w", "part": "WOODWINDS"}, {"audio_id": "s", "stem_type": "synth"}], "synth", 1, "s"),
    # no take field: order in the list
    ([{"audio_id": "d1", "stem": "drums"}, {"audio_id": "d2", "stem": "drums"}], "drums", 2, "d2"),
])
def test_pick_stem_shapes(stems, part, take, want):
    assert r.SunoPickStem().run(json.dumps({"status": "complete", "stems": stems}), part, take) == (want,)


def test_pick_stem_bad_input():
    with pytest.raises(g.SunoError, match="must come from"):
        r.SunoPickStem().run("not json", "vocals", 1)
    with pytest.raises(g.SunoError, match="must come from"):
        r.SunoPickStem().run("[1, 2]", "vocals", 1)
    with pytest.raises(g.SunoError, match="It has: instrumental, vocals"):
        r.SunoPickStem().run(json.dumps(GROUP_TWO), "drums", 1)


def test_normalize_part():
    assert r.normalize_part("Backing_Vocals") == "backing vocals"
    assert r.normalize_part("Lead Vocals") == "vocals"
    assert r.normalize_part("stem") == ""
    assert r.normalize_part("Strings") == "strings"
    assert r.normalize_part("bass") == "bass" and r.normalize_part("bassoon") == ""
