import json

import pytest

from suno_ext import extras as ex
from suno_ext import generate as g
from fakes import FakeResponse


class FakeClient:
    def __init__(self, replies):
        self.replies, self.calls = replies, []

    def call_tool(self, name, args=None):
        self.calls.append((name, args))
        rep = self.replies[name]
        return rep(args) if callable(rep) else rep.pop(0)


def done(a):
    return {"id": a.get("id") or a["ids"][0], "status": "complete", "metadata": {"duration": 60}}


@pytest.fixture
def patch(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ex.time, "sleep", lambda s: None)

    def _p(replies):
        fc = FakeClient({"audio-wait": done, **replies})
        monkeypatch.setattr(g, "shared_client", lambda: fc)
        return fc
    return _p


def last(fc, tool):
    return [a for n, a in fc.calls if n == tool][-1]


def test_sounds(patch):
    fc = patch({"sounds-create": lambda a: {"clip_ids": ["s1", "s2"]}})
    out = ex.SunoSounds().run("rain on a tin roof", True, 90, "Am", 1)
    args = last(fc, "sounds-create")
    assert {k: v for k, v in args.items() if k != "idempotency_key"} == {
        "description": "rain on a tin roof", "loop": True, "tempo": 90, "key": "Am"}
    assert out["result"][0] == "s1,s2"


def test_sounds_dry_run_price(patch):
    fc = patch({"account-usage": lambda a: {"credits_left": 100}})
    out = ex.SunoSounds().run("boom", False, 0, "auto", 1, dry_run=True)
    assert "about 2 credits" in out["ui"]["text"][0]
    assert [n for n, _ in fc.calls] == ["account-usage"]


def test_speech_script_and_prompt_rules(patch):
    fc = patch({"speech-create": lambda a: {"id": "v1"}})
    ex.SunoSpeech().run("script (read my words)", "Hello there", 1, style="calm narrator", duration_seconds=20,
                        duration_strict="off")
    args = last(fc, "speech-create")
    assert args["script"] == "Hello there" and args["style"] == "calm narrator"
    assert args["duration"] == 20 and args["duration_strict"] is False
    with pytest.raises(g.SunoError, match="Style only works with a script"):
        ex.SunoSpeech().run("prompt (Suno writes the words)", "an intro", 1, style="warm")
    ex.SunoSpeech().run("prompt (Suno writes the words)", "an intro", 1)
    assert "prompt" in last(fc, "speech-create") and "script" not in last(fc, "speech-create")


def test_mashup(patch):
    fc = patch({"audio-mashups-create": lambda a: {"clip_ids": ["m1", "m2"]}})
    ex.SunoMashup().run("a,b", 1, "c,d", 2, 1, style="dream pop", audio_influence=0.7, variety=2)
    args = last(fc, "audio-mashups-create")
    assert (args["id"], args["additional_audio_id"]) == ("a", "d")
    assert args["controls"] == {"audio_influence": 0.7, "variety": 2} and args["style"] == "dream pop"
    with pytest.raises(g.SunoError, match="two different"):
        ex.SunoMashup().run("a", 1, "a", 1, 1)


def test_remix_uses_reference_songs(patch):
    fc = patch({"audio-create": lambda a: {"clip_ids": ["r1", "r2"]}})
    ex.SunoRemix().run("a,b,c", "remaster it", 1, use_songs="1,3")
    args = last(fc, "audio-create")
    assert args["reference_audio_ids"] == ["a", "c"] and args["description"] == "remaster it"
    assert "style" not in args and "lyrics" not in args


def test_midi_polls_and_saves(patch, monkeypatch, tmp_path):
    fc = patch({"audio-midi": [{"status": "processing"},
                               {"status": "ok", "url": "https://cdn/x.mid",
                                "instruments": [{"name": "Piano", "notes": 120}]}]})
    monkeypatch.setattr(ex, "fetch_bytes", lambda url: b"MThd-fake")
    path, inst, _ = ex.SunoMIDI().run("abcdef123", 1, 60)["result"]
    assert path.endswith("abcdef12.mid") and inst == "Piano (120)"
    assert (tmp_path / "output" / "suno" / "abcdef12.mid").read_bytes() == b"MThd-fake"
    assert [n for n, _ in fc.calls].count("audio-midi") == 2


class FakePost:
    def __init__(self):
        self.posts = []

    def post(self, url, files=None, timeout=None):
        self.posts.append((url, files))
        return FakeResponse(204, None, text="")


def test_midi_upload_and_generate_with_score(patch, tmp_path):
    (tmp_path / "score.mid").write_bytes(b"MThd" + b"\0" * 20)
    fc = patch({"midi-upload-create": lambda a: {"midi_upload_id": "mu1", "upload_url": "https://s3/up",
                                                 "upload_fields": {"key": "k", "policy": "p"}},
                "midi-upload-complete": lambda a: {"midi_upload_id": "mu1", "status": "ready"},
                "audio-create": lambda a: {"clip_ids": ["c1", "c2"]}})
    http = FakePost()
    mid = ex.SunoMIDIUpload().run(str(tmp_path / "score.mid"), http=http)["result"][0]
    assert mid == "mu1"
    names = [f[0] for f in http.posts[0][1]]
    assert names == ["key", "policy", "file"]  # fields first, file last
    g.SunoGenerateSimple().run("", False, 1, midi_upload_id=mid)
    assert last(fc, "audio-create")["midi_upload_id"] == "mu1"
    with pytest.raises(g.SunoError, match="v6-wild"):
        g.SunoGenerateSimple().run("x", False, 1, model="v5", midi_upload_id=mid)
