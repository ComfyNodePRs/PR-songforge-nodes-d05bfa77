import json

import numpy as np
import pytest

from suno_ext import generate as g
from suno_ext import library as lib
from fakes import FakeResponse


class FakeClient:
    def __init__(self, replies):
        self.replies = replies
        self.calls = []

    def call_tool(self, name, args=None):
        self.calls.append((name, args))
        rep = self.replies[name]
        return rep(args) if callable(rep) else rep.pop(0)


def clip(cid, **kw):
    base = {"id": cid, "status": "complete", "title": f"Song {cid}", "song_url": f"https://suno.com/song/{cid}",
            "metadata": {"duration": 95.5, "tags": "dream pop, airy", "prompt": "[Verse]\nla la"}}
    base.update(kw)
    return base


@pytest.fixture
def patch(monkeypatch, tmp_path):
    monkeypatch.setenv("SUNO_EXT_CONFIG_DIR", str(tmp_path))

    def _p(replies):
        fc = FakeClient(replies)
        monkeypatch.setattr(g, "shared_client", lambda: fc)
        return fc
    return _p


def test_library_list_and_pick(patch):
    fc = patch({"library-list": lambda a: {"items": [clip("a"), clip("b")], "next_cursor": "c"}})
    out = lib.SunoLibrary().run("my songs", "", 10, 2, origin="upload", visibility="any")
    cid, ids, text, _ = out["result"]
    assert (cid, ids) == ("b", "a,b")
    assert fc.calls[0] == ("library-list", {"limit": 30, "origin": "upload"})
    assert "Song a | 96 s | dream pop" in text


def test_library_search_needs_query_and_liked_has_no_filters(patch):
    fc = patch({"library-search": lambda a: {"clips": [clip("x")]},
                "library-liked": lambda a: {"items": [clip("y")]}})
    with pytest.raises(g.SunoError):
        lib.SunoLibrary().run("search", " ", 10, 1)
    assert lib.SunoLibrary().run("search", "rain", 5, 1)["result"][0] == "x"
    assert fc.calls[-1] == ("library-search", {"limit": 15, "query": "rain"})
    lib.SunoLibrary().run("liked by me (anyone's)", "", 5, 1, origin="cover", only_liked=True)
    assert fc.calls[-1] == ("library-liked", {"limit": 15})


def test_library_skips_stems_by_default(patch):
    items = [clip("s1", title="Neon - Instrumental"), clip("s2", title="Neon - Vocals"),
             clip("full", title="Neon"), clip("t", title="Rock - Paper - Scissors")]
    fc = patch({"library-list": lambda a: {"items": [dict(i) for i in items]}})
    cid, ids, text, _ = lib.SunoLibrary().run("my songs", "", 10, 1)["result"]
    assert (cid, ids) == ("full", "full,t")
    assert "2 stem(s) left out" in text
    cid, ids, _, _ = lib.SunoLibrary().run("my songs", "", 2, 1, skip_stems=False)["result"]
    assert (cid, ids) == ("s1", "s1,s2")
    assert fc.calls[-1] == ("library-list", {"limit": 2})


def test_library_lists_stems_when_there_is_nothing_else(patch):
    patch({"library-list": lambda a: {"items": [clip("s1", title="Neon - Drums")]}})
    _, _, text, _ = lib.SunoLibrary().run("my songs", "", 10, 1)["result"]
    assert "Only stems found" in text


def test_library_items_shapes():
    assert lib.library_items({"items": [clip("a")]})[0]["id"] == "a"
    assert lib.library_items({"weird": [clip("a")]})[0]["id"] == "a"
    assert lib.library_items({"items": []}) == []


def _audio(seconds=0.5, rate=8000):
    t = np.linspace(0, seconds, int(seconds * rate), endpoint=False)
    wave_ = np.stack([np.sin(2 * np.pi * 440 * t)] * 2).astype(np.float32)[None, ...]
    return {"waveform": wave_, "sample_rate": rate}


def test_encode_audio_wav_round_trip():
    data, ext = lib.encode_audio(_audio(), "wav")
    assert ext == "wav" and data[:4] == b"RIFF"
    back = g.decode_audio(data)
    assert back["sample_rate"] == 8000 and np.asarray(back["waveform"]).shape[1:] == (2, 4000)


def test_encode_audio_mp3_or_wav_fallback():
    data, ext = lib.encode_audio(_audio(rate=44100), "mp3")
    assert ext in ("mp3", "wav") and len(data) > 100


class FakePut:
    def __init__(self, status=200):
        self.status, self.puts = status, []

    def put(self, url, data=None, headers=None, timeout=None):
        self.puts.append((url, len(data), headers))
        return FakeResponse(self.status, {})


def test_upload_flow_and_reuse(patch):
    fc = patch({
        "audio-upload-create": lambda a: {"id": "sess1", "upload_url": "https://s3/put?sig=1",
                                          "upload_page_url": "https://suno.com/up"},
        "audio-upload-complete": lambda a: {"id": "clip9", "status": "queued"},
        "audio-wait": lambda a: clip("clip9", title="Mine"),
    })
    put = FakePut()
    cid, c = lib.upload_bytes(b"ID3fake-mp3", "mp3", "Mine", http=put)
    assert cid == "clip9" and c["title"] == "Mine"
    assert put.puts[0][0] == "https://s3/put?sig=1" and put.puts[0][2]["Content-Type"] == "audio/mpeg"
    assert ("audio-upload-complete", {"id": "sess1", "title": "Mine"}) in fc.calls
    # same bytes again: no second upload
    n = len(fc.calls)
    assert lib.upload_bytes(b"ID3fake-mp3", "mp3", "Mine", http=put)[0] == "clip9"
    assert [c[0] for c in fc.calls[n:]] == ["audio-wait"] and len(put.puts) == 1


def test_upload_refused_by_storage(patch):
    patch({"audio-upload-create": lambda a: {"id": "s", "upload_url": "https://s3/x"}})
    with pytest.raises(g.SunoError, match="HTTP 403"):
        lib.upload_bytes(b"x", "wav", "", http=FakePut(403))


def test_upload_node_needs_input(patch):
    patch({})
    with pytest.raises(g.SunoError, match="Connect an AUDIO"):
        lib.SunoUploadAudio().run("t", "mp3")


def test_song_info(patch, monkeypatch):
    patch({"audio-retrieve": lambda a: clip(a["id"])})
    out = lib.SunoSongInfo().run("a,b", 2)
    cid, title, lyrics, style, dur, url, image, raw = out["result"]
    assert (cid, title, style, dur) == ("b", "Song b", "dream pop, airy", 95.5)
    assert lyrics.startswith("[Verse]") and url.endswith("/b")
    assert json.loads(raw)["id"] == "b"


def test_voice_picker_and_create_link(patch):
    fc = patch({"voices-list": [{"items": [{"id": "v1", "name": "Me", "status": "ready"},
                                           {"id": "v2", "name": "Alto", "status": "ready"}]},
                                {"items": []}],
                "voices-start": lambda a: {"url": "https://suno.com/create-voice"}})
    vid, text, _ = lib.SunoVoice().run("own", "", 2)["result"]
    assert vid == "v2" and "1. Me | v1" in text
    with pytest.raises(g.SunoError, match="https://suno.com/create-voice"):
        lib.SunoVoice().run("loved", "nobody", 1)
    assert fc.calls[-2] == ("voices-list", {"collection": "loved", "limit": 50, "query": "nobody"})


def test_custom_model_follows_pages_and_checks_can_use(patch):
    fc = patch({"custom-models-list": [{"items": [{"id": "m1", "name": "Mine", "can_use": False}],
                                        "next_cursor": "p2"},
                                       {"items": [{"id": "m2", "name": "Two"}]}]})
    assert lib.SunoCustomModel().run("shared", "", 2)["result"][0] == "m2"
    assert fc.calls[1][1]["cursor"] == "p2"
    fc.replies["custom-models-list"] = [{"items": [{"id": "m1", "name": "Mine", "can_use": False}]}]
    with pytest.raises(g.SunoError, match="needs a suno.com plan"):
        lib.SunoCustomModel().run("own", "", 1)
