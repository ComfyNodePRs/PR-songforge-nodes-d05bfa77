import json

import pytest

from suno_ext import generate as g
from suno_ext import remix as r


class FakeClient:
    def __init__(self, replies):
        self.replies = replies
        self.calls = []

    def call_tool(self, name, args=None):
        self.calls.append((name, args))
        rep = self.replies[name]
        return rep(args) if callable(rep) else rep.pop(0)


def done(a):
    return {"id": a.get("id") or a["ids"][0], "status": "complete", "duration": 120.0}


@pytest.fixture
def patch(monkeypatch):
    def _p(replies):
        fc = FakeClient(replies)
        monkeypatch.setattr(g, "shared_client", lambda: fc)
        return fc
    return _p


def test_extend_from_end_of_song(patch):
    fc = patch({"audio-wait": done,
                "audio-extensions-create": lambda a: {"clip_ids": ["e1", "e2"]}})
    out = r.SunoExtend().run("s1,s2", 2, 0.0, 1, instrumental="instrumental", style="darker")
    name, args = fc.calls[-1]
    assert name == "audio-extensions-create"
    assert args["id"] == "s2" and args["continue_at"] == 119.5 and args["instrumental"] is True
    assert args["style"] == "darker" and "lyrics" not in args and "controls" not in args
    assert out["result"][0] == "e1,e2"


def test_cover_and_keys_differ_by_tool(patch):
    fc = patch({"audio-wait": done, "audio-covers-create": lambda a: {"clip_ids": ["c1", "c2"]}})
    r.SunoCover().run("s1", 1, "acoustic folk", 1, audio_influence=0.7)
    args = fc.calls[-1][1]
    assert args["style"] == "acoustic folk" and args["controls"] == {"audio_influence": 0.7}
    assert args["idempotency_key"] != g.idempotency_key({k: v for k, v in args.items()
                                                         if k != "idempotency_key"}, 1)


def test_full_song(patch):
    patch({"audio-wait": done, "audio-full-song": lambda a: {"id": "full1", "status": "queued"}})
    out = r.SunoFullSong().run("e1,e2", 1)
    assert out["result"][0] == "full1"


def test_stems_poll_and_pick(patch):
    group_done = {"id": "g1", "status": "complete", "stems": [
        {"stem": "vocals", "take": 1, "audio_id": "v1"},
        {"stem": "instrumental", "take": 1, "audio_id": "i1"},
        {"stem": "vocals", "take": 2, "audio_id": "v2"},
        {"stem": "instrumental", "take": 2, "audio_id": "i2"}]}
    fc = patch({"audio-wait": done,
                "audio-stems-create": lambda a: {"id": "g1", "status": "pending"},
                "audio-stems-retrieve": [{"id": "g1", "status": "pending"}, group_done]})
    out = r.SunoStems().run("s1", 1, "two", 1, 600, sleep=lambda s: None)
    stems_json, ids, _ = out["result"]
    assert ids == "v1,i1,v2,i2"
    assert [c[0] for c in fc.calls].count("audio-stems-retrieve") == 2
    assert r.SunoPickStem().run(stems_json, "vocals", 2) == ("v2",)
    assert r.SunoPickStem().run(stems_json, "instrumental", 1) == ("i1",)
    with pytest.raises(g.SunoError, match="No 'drums'"):
        r.SunoPickStem().run(stems_json, "drums", 1)


def test_pick_stem_vocals_not_backing():
    grp = json.dumps({"stems": [{"name": "Backing Vocals", "audio_id": "b"}, {"name": "Vocals", "audio_id": "v"}]})
    assert r.SunoPickStem().run(grp, "vocals", 1) == ("v",)


def test_stems_dry_run_shows_price_and_spends_nothing(patch):
    fc = patch({"audio-wait": lambda a: {"id": "s1", "status": "complete"},
                "account-usage": lambda a: {"credits_left": 500}})
    out = r.SunoStems().run("s1", 1, "twelve", 1, 600, dry_run=True)
    assert "about 50 credits" in out["ui"]["text"][0]
    assert "audio-stems-create" not in [c[0] for c in fc.calls]
