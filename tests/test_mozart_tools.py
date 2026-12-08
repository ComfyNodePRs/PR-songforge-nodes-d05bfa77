import io
import json

import pytest
from PIL import Image

from fakes import FakeResponse
from suno_ext import mozart as mz
from suno_ext import mozart_client as mc
from suno_ext import mozart_tools as mt
from test_mozart import Router, job, ok


@pytest.fixture
def use(monkeypatch):
    def _use(routes):
        r = Router(routes)
        monkeypatch.setattr(mz, "client", lambda: mc.MozartClient("mz_test_key_123456", http=r, sleep=lambda s: None))
        monkeypatch.setattr(mt, "client", lambda: mc.MozartClient("mz_test_key_123456", http=r, sleep=lambda s: None))
        return r
    return _use


def _png():
    buf = io.BytesIO()
    Image.new("RGB", (8, 4), (255, 0, 0)).save(buf, "PNG")
    return buf.getvalue()


def test_lyrics_feeds_generate_and_replays(use):
    r = use({("POST", "lyrics"): lambda kw: ok({"dry_run": False, "title": "Spring", "lyrics": "[Verse]\nSun",
                                               "credits_charged": 0})})
    out = mt.MozartLyrics().run("spring", 3, language="English")
    assert out["result"] == ("[Verse]\nSun", "Spring")
    kw = r.posts("lyrics")[0]
    assert kw["json"] == {"prompt": "spring", "language": "English"}
    assert kw["headers"]["idempotency-key"] == mc.idempotency_key("lyrics", kw["json"], 3)


def test_lyrics_needs_prompt(use):
    use({})
    with pytest.raises(mc.MozartError, match="prompt"):
        mt.MozartLyrics().run("  ", 1)


def test_song_info(use):
    use({("GET", "songs/s2"): ok({"id": "s2", "title": "Night", "status": "ready", "duration_seconds": 182.4,
                                  "lyrics": "la", "prompt": "synthwave", "model": "hans-2",
                                  "visibility": "private", "app_url": "https://mozartai.com/s/s2"})})
    title, lyrics, prompt, dur, summary, _ = mt.MozartSongInfo().run("s1,s2", 2)["result"]
    assert (title, lyrics, prompt, dur) == ("Night", "la", "synthwave", 182.4)
    assert "182 s" in summary and "https://mozartai.com/s/s2" in summary


def test_library_lists_and_picks(use):
    songs = [{"id": f"s{i}", "title": f"T{i}", "status": "ready", "duration_seconds": 100 + i,
              "created_at": "2026-12-08T14:59:00Z"} for i in range(3)]
    r = use({("GET", "songs"): ok({"data": songs, "has_more": False, "next_cursor": None})})
    song_id, ids, listing = mt.MozartLibrary().run(2, 3, "api", 0)["result"]
    assert song_id == "s1" and ids == "s0,s1,s2" and listing.startswith("1. T0 - ready, 100 s")
    assert r.calls[0][2]["params"] == {"limit": 3, "source": "api"}
    # Asking for a number past the end gives the last song.
    assert mt.MozartLibrary().run(50, 3, "any", 0)["result"][0] == "s2"


def test_library_empty(use):
    use({("GET", "songs"): ok({"data": []})})
    with pytest.raises(mc.MozartError, match="No Mozart songs"):
        mt.MozartLibrary().run(1, 20, "any", 0)


def test_cover_art_makes_and_loads_image(use, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    done = job("succeeded", kind="cover_art", jid="ca1", credits_charged=0,
               outputs=[{"type": "image", "url": "https://cdn.example/a.png"}])
    r = use({("GET", "songs/s1"): ok({"id": "s1", "status": "ready", "title": "T"}),
             ("POST", "songs/s1/cover-art"): lambda kw: ok({"job": job(kind="cover_art", jid="ca1")}, 202),
             ("POST", "jobs/wait"): lambda kw: ok({"jobs": [done], "all_settled": True})})
    monkeypatch.setattr(mt, "fetch_bytes", lambda url: _png())
    out = mt.MozartCoverArt().run("s1", 1, "make new", 1, 600, prompt="neon city")
    image, url = out["result"]
    assert url == "https://cdn.example/a.png" and tuple(image.shape) == (1, 4, 8, 3)
    assert float(image[0, 0, 0, 0]) == 1.0
    kw = r.posts("songs/s1/cover-art")[0]
    assert kw["json"] == {"prompt": "neon city"}
    assert kw["headers"]["idempotency-key"] == mc.idempotency_key("songs/s1/cover-art", {"prompt": "neon city"}, 1)
    shown = out["ui"]["images"][0]
    assert shown["type"] == "temp" and (tmp_path / "temp" / "mozart" / shown["filename"]).exists()


def test_cover_art_load_current_spends_nothing(use, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    r = use({("GET", "songs/s1"): ok({"id": "s1", "status": "ready", "cover_art_url": "https://cdn.example/c.png"})})
    monkeypatch.setattr(mt, "fetch_bytes", lambda url: _png())
    assert mt.MozartCoverArt().run("s1", 1, "load current", 1, 600)["result"][1] == "https://cdn.example/c.png"
    assert not [c for c in r.calls if c[0] == "POST"]


def test_limits_summary(use):
    use({("GET", "limits"): ok({"limits": [
        {"name": "requests.read", "window": "minute", "limit": 300, "used": 8, "remaining": 292,
         "resets_at": "2026-12-08T15:51:09.333Z"},
        {"name": "songs.day", "window": "day", "limit": 150, "used": 4, "remaining": 146, "resets_at": None},
        {"name": "stemSplits", "window": "day", "limit": 100, "used": 2, "remaining": 98,
         "resets_at": "2026-12-09T00:00:00.000Z"},
        {"name": "coverArt", "window": "day", "limit": 300, "used": 0, "remaining": 300,
         "resets_at": "2026-12-09T00:00:00.000Z"},
        {"name": "keyDailyCredits", "window": "day", "limit": 3750, "used": 167, "remaining": 3583,
         "resets_at": "2026-12-09T00:00:00.000Z"}]})})
    summary = mt.MozartLimits().run(0)["result"][0]
    assert summary.splitlines()[:3] == [
        "Credits today (this key): 167 of 3750 used, 3583 left (resets 2026-12-09 00:00 UTC)",
        "Song runs today: 4 of 150 used, 146 left",
        "Stem splits today: 2 of 100 used, 98 left (resets 2026-12-09 00:00 UTC)"]
    assert "Read requests this minute: 8 of 300 used" in summary and "Cover art" not in summary
    assert "Cover art today: 0 of 300 used" in mt.MozartLimits().run(0, "all")["result"][0]


def test_tool_nodes_registered():
    from suno_ext.nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS
    for name in mt.NODE_CLASS_MAPPINGS:
        assert name in NODE_CLASS_MAPPINGS and name in NODE_DISPLAY_NAME_MAPPINGS
        NODE_CLASS_MAPPINGS[name].INPUT_TYPES()
