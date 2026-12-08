import io
import json
import wave

import numpy as np
import pytest
import requests

from fakes import FakeResponse
from suno_ext import mozart as mz
from suno_ext import mozart_client as mc

BASE = "https://api.mozartai.com/v1"


class Router:
    """Fake requests.Session: routes (METHOD, path) to a list of replies (popped) or a callable."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def _hit(self, method, url, kw):
        path = url.replace(BASE + "/", "")
        self.calls.append((method, path, kw))
        r = self.routes[(method, path)]
        if callable(r):
            return r(kw)
        return r.pop(0) if isinstance(r, list) else r

    def get(self, url, **kw):
        return self._hit("GET", url, kw)

    def post(self, url, **kw):
        return self._hit("POST", url, kw)

    def posts(self, path):
        return [kw for m, p, kw in self.calls if m == "POST" and p == path]


def job(status="queued", kind="song", jid="j1", **extra):
    return {"id": jid, "object": "job", "kind": kind, "status": status, "song_ids": ["s1", "s2"],
            "outputs": [], "credits_charged": None, "credits_refunded": False, "error": None,
            "poll_after_seconds": 5, **extra}


def ok(body, status=200):
    return FakeResponse(status, body)


@pytest.fixture
def use(monkeypatch):
    def _use(routes):
        r = Router(routes)
        monkeypatch.setattr(mz, "client", lambda: mc.MozartClient("mz_test_key_123456", http=r, sleep=lambda s: None))
        return r
    return _use


# ---------------------------------------------------------------- client

def test_idempotency_key_stable_and_sensitive():
    k = mc.idempotency_key("songs", {"prompt": "x"}, 1)
    assert k == mc.idempotency_key("songs", {"prompt": "x"}, 1)
    assert k != mc.idempotency_key("songs", {"prompt": "x"}, 2)
    assert k != mc.idempotency_key("covers", {"prompt": "x"}, 1)
    assert k != mc.idempotency_key("songs", {"prompt": "y"}, 1)
    assert 1 <= len(k) <= 255


def test_rate_limited_write_retries_with_same_key():
    sleeps = []
    r = Router({("POST", "songs"): [
        FakeResponse(429, {"error": {"code": "PUBLIC_API_RATE_LIMITED", "message": "slow down",
                                     "details": {"retry_after_seconds": 7}}}, headers={}),
        FakeResponse(503, {"error": {"code": "service_unavailable", "message": "busy"}},
                     headers={"Retry-After": "2"}),
        ok({"job": job()}, 202)]})
    c = mc.MozartClient("k" * 20, http=r, sleep=sleeps.append)
    res = c.post("songs", {"prompt": "x"}, idem="abc")
    assert res["job"]["id"] == "j1"
    keys = [kw["headers"]["idempotency-key"] for kw in r.posts("songs")]
    assert keys == ["abc", "abc", "abc"]
    assert sleeps == [7.0, 2.0]
    assert r.posts("songs")[0]["headers"]["Authorization"] == "Bearer " + "k" * 20


def test_write_without_key_is_never_resent():
    r = Router({("POST", "lyrics"): [FakeResponse(500, {"error": {"message": "x"}})]})
    c = mc.MozartClient("k" * 20, http=r, sleep=lambda s: None)
    with pytest.raises(mc.MozartError):
        c.post("lyrics", {"prompt": "x"})
    assert len(r.calls) == 1


def test_connection_error_retried_only_with_idempotency_key():
    calls = []

    def flaky(kw):
        calls.append(1)
        if len(calls) == 1:
            raise requests.ConnectionError("boom")
        return ok({"job": job()}, 202)

    r = Router({("POST", "songs"): flaky})
    c = mc.MozartClient("k" * 20, http=r, sleep=lambda s: None)
    assert c.post("songs", {}, idem="abc")["job"]["id"] == "j1"
    assert len(calls) == 2


def test_insufficient_credits_is_not_retried_and_is_readable():
    r = Router({("POST", "songs"): [FakeResponse(402, {"error": {
        "type": "insufficient_credits", "code": "INSUFFICIENT_CREDITS", "message": "Not enough credits",
        "request_id": "req_1"}})]})
    c = mc.MozartClient("k" * 20, http=r, sleep=lambda s: None)
    with pytest.raises(mc.MozartError) as e:
        c.post("songs", {}, idem="abc")
    assert e.value.status == 402 and e.value.code == "INSUFFICIENT_CREDITS"
    assert "req_1" in str(e.value) and "credits" in str(e.value)
    assert len(r.calls) == 1


def test_missing_key_message(monkeypatch, tmp_path):
    monkeypatch.delenv("MOZART_API_KEY", raising=False)
    monkeypatch.setenv("SUNO_EXT_CONFIG_DIR", str(tmp_path))
    with pytest.raises(mc.MozartError, match="Mozart API Key"):
        mc.MozartClient(http=Router({})).get("me")


def test_key_storage_and_env_precedence(monkeypatch, tmp_path):
    monkeypatch.delenv("MOZART_API_KEY", raising=False)
    monkeypatch.setenv("SUNO_EXT_CONFIG_DIR", str(tmp_path))
    # Default action saves a pasted key and tells the browser to clear the box.
    out = mz.MozartApiKey().run(api_key="  mz_live_abcdefghijkl  ")
    has_key, text = out["result"]
    assert has_key is True and "mz_liv...ijkl" in text and "mz_live_abcdefghijkl" not in text
    assert out["ui"]["clear_api_key"] == [True]
    assert mc.api_key() == "mz_live_abcdefghijkl"
    # Empty box: status only, nothing to clear, key still there.
    out = mz.MozartApiKey().run()
    assert out["result"][0] is True and out["ui"]["clear_api_key"] == [False]
    monkeypatch.setenv("MOZART_API_KEY", "env_key_value_123456")
    assert mc.api_key() == "env_key_value_123456" and "environment" in mc.key_source()
    monkeypatch.delenv("MOZART_API_KEY")
    assert mz.MozartApiKey().run("remove saved key")["result"][0] is False


def test_paid_nodes_take_has_key_input():
    for cls in (mz.MozartGenerate, mz.MozartCover, mz.MozartEditSection, mz.MozartStems, mz.MozartMidi,
                mz.MozartAccount):
        opt = cls.INPUT_TYPES()["optional"]
        assert opt["has_key"][0] == "BOOLEAN" and opt["has_key"][1]["forceInput"] is True


def test_example_workflows_run_key_node_first():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "examples"
    for name in ("06-mozart-song.json", "07-mozart-stems.json"):
        wf = json.loads((root / name).read_text(encoding="utf-8"))
        key = next(n for n in wf["nodes"] if n["type"] == "MozartApiKey")
        assert key["widgets_values"][1] == ""  # never ship a key in an example
        gens = [n for n in wf["nodes"] if n["type"] == "MozartGenerate"]
        for g in gens:
            hk = next(i for i in g["inputs"] if i["name"] == "has_key")
            link = next(lk for lk in wf["links"] if lk[0] == hk["link"])
            assert link[1] == key["id"]


# ------------------------------------------------------------------ nodes

def test_generate_sends_body_and_stable_key(use):
    r = use({("POST", "songs"): lambda kw: ok({"dry_run": False, "job": job()}, 202),
             ("GET", "models"): ok({"data": [{"id": "hans-2", "max_duration_seconds": 240}]})})
    out = mz.MozartGenerate().run("dark techno", False, 4, lyrics="[Verse]\nhello", title="T",
                                  duration_seconds=90)
    ids, first, second, job_id, _ = out["result"]
    assert (ids, first, second, job_id) == ("s1,s2", "s1", "s2", "j1")
    kw = r.posts("songs")[0]
    assert kw["json"] == {"prompt": "dark techno", "model": "hans-2", "lyrics": "[Verse]\nhello",
                          "title": "T", "duration_seconds": 90}
    assert kw["headers"]["idempotency-key"] == mc.idempotency_key("songs", kw["json"], 4)
    # Same inputs again: same key, so Mozart replays the first job instead of charging.
    mz.MozartGenerate().run("dark techno", False, 4, lyrics="[Verse]\nhello", title="T", duration_seconds=90)
    assert r.posts("songs")[1]["headers"]["idempotency-key"] == kw["headers"]["idempotency-key"]


def test_generate_drops_duration_when_model_picks_its_own(use):
    # hans-2 has max_duration_seconds null and answers 400 GENERATION_INPUT_NOT_SUPPORTED_BY_MODEL.
    r = use({("POST", "songs"): lambda kw: ok({"dry_run": True, "job": None, "estimate": {}}, 202),
             ("GET", "models"): ok({"object": "list", "data": [{"id": "hans-2", "max_duration_seconds": None}]})})
    out = mz.MozartGenerate().run("x", False, 1, lyrics="custom", title="mozart", duration_seconds=20, dry_run=True)
    assert "duration_seconds" not in r.posts("songs")[0]["json"]
    assert "picks its own length" in out["ui"]["text"][0]


def test_generate_caps_duration_to_model_max(use):
    r = use({("POST", "songs"): lambda kw: ok({"job": job()}, 202),
             ("GET", "models"): ok({"data": [{"id": "hans-2", "max_duration_seconds": 120}]})})
    mz.MozartGenerate().run("x", False, 1, duration_seconds=200)
    assert r.posts("songs")[0]["json"]["duration_seconds"] == 120


def test_generate_rejects_lyrics_with_instrumental(use):
    use({})
    with pytest.raises(mc.MozartError, match="combined"):
        mz.MozartGenerate().run("x", True, 1, lyrics="la la")


def test_generate_dry_run_starts_nothing(use):
    r = use({("POST", "songs"): lambda kw: ok({"dry_run": True, "job": None, "estimate": {
        "credits_required": 25, "balance": 100, "balance_after": 75}}, 202)})
    out = mz.MozartGenerate().run("x", False, 1, dry_run=True)
    assert out["result"][:4] == ("", "", "", "")  # ExecutionBlocker inside ComfyUI
    assert "25 credits" in out["ui"]["text"][0]
    assert r.posts("songs")[0]["json"]["dry_run"] is True


def test_dry_run_blocks_downstream_inside_comfyui(monkeypatch, use):
    import sys
    import types

    class ExecutionBlocker:
        def __init__(self, message):
            self.message = message

    mod = types.ModuleType("comfy_execution.graph")
    mod.ExecutionBlocker = ExecutionBlocker
    monkeypatch.setitem(sys.modules, "comfy_execution", types.ModuleType("comfy_execution"))
    monkeypatch.setitem(sys.modules, "comfy_execution.graph", mod)
    use({("POST", "songs"): lambda kw: ok({"dry_run": True, "job": None, "estimate": {}}, 202)})
    out = mz.MozartGenerate().run("x", False, 1, dry_run=True)
    assert all(isinstance(v, ExecutionBlocker) and v.message is None for v in out["result"][:4])
    assert json.loads(out["result"][4])["dry_run"] is True


def test_wait_loops_until_settled(use):
    r = use({("POST", "jobs/wait"): [
        ok({"jobs": [job("running")], "all_settled": False, "poll_after_seconds": 5}),
        ok({"jobs": [job("succeeded", credits_charged=25)], "all_settled": True})]})
    out = mz.MozartWait().run("j1", "complete", 600)
    assert out["result"][0] == "s1,s2" and "25 credits" in out["result"][1]
    assert r.posts("jobs/wait")[0]["json"]["job_ids"] == ["j1"]
    assert r.posts("jobs/wait")[0]["json"]["wait_seconds"] == 25
    assert "idempotency-key" not in r.posts("jobs/wait")[0]["headers"]


def _wav_bytes():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes((np.zeros((441, 2), dtype=np.int16)).tobytes())
    return buf.getvalue()


def test_load_audio_waits_downloads_and_saves(use, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    r = use({("GET", "songs/s2"): [ok({"id": "s2", "status": "generating"}),
                                   ok({"id": "s2", "status": "ready", "title": "Night Drive"})],
             ("POST", "songs/s2/download"): lambda kw: ok({"song_id": "s2", "format": "wav",
                                                           "url": "https://cdn.example/s2.wav",
                                                           "url_expires_at": "2030-01-01T00:00:00Z"})})
    data = _wav_bytes()
    monkeypatch.setattr(mz, "fetch_bytes", lambda url: data)
    out = mz.MozartLoadAudio().run("s1,s2", "wav", song=2)
    audio, title = out["result"]
    assert title == "Night Drive" and audio["sample_rate"] == 44100
    assert r.posts("songs/s2/download")[0]["json"] == {"format": "wav"}
    saved = out["ui"]["audio"][0]
    assert saved["subfolder"] == "mozart" and saved["filename"] == "Night_Drive_s1-2.wav"
    assert (tmp_path / "output" / "mozart" / saved["filename"]).read_bytes() == data


def test_cover_body(use):
    r = use({("GET", "songs/s1"): ok({"id": "s1", "status": "ready"}),
             ("POST", "covers"): lambda kw: ok({"job": job(kind="cover", jid="c1")}, 202)})
    out = mz.MozartCover().run("s1,s2", 1, "acoustic folk", 1, instrumental=True, prompt_strength=0.7)
    assert out["result"][3] == "c1"
    assert r.posts("covers")[0]["json"] == {"source_song_id": "s1", "prompt": "acoustic folk",
                                            "model": "hans-2-cover", "instrumental": True,
                                            "prompt_strength": 0.7}


def test_edit_section_checks_length(use):
    use({("GET", "songs/s1"): ok({"id": "s1", "status": "ready", "duration_seconds": 100})})
    with pytest.raises(mc.MozartError, match="3-60"):
        mz.MozartEditSection().run("s1", 1, 10.0, 11.0, 1, prompt="x")
    with pytest.raises(mc.MozartError, match="past the song"):
        mz.MozartEditSection().run("s1", 1, 90.0, 110.0, 1, prompt="x")


def test_edit_section_body(use):
    r = use({("GET", "songs/s1"): ok({"id": "s1", "status": "ready", "duration_seconds": 100}),
             ("POST", "inpaints"): lambda kw: ok({"job": job(kind="inpaint", jid="i1")}, 202)})
    mz.MozartEditSection().run("s1", 1, 30.0, 45.0, 2, prompt="add a sax solo")
    kw = r.posts("inpaints")[0]
    assert kw["json"] == {"source_song_id": "s1", "start_seconds": 30.0, "end_seconds": 45.0,
                          "prompt": "add a sax solo"}
    assert kw["headers"]["idempotency-key"] == mc.idempotency_key("inpaints", kw["json"], 2)


STEMS_DONE = job("succeeded", kind="stems", jid="st1", credits_charged=69, outputs=[
    {"type": "stem", "label": "Vocals", "url": "https://cdn.example/v.wav", "url_expires_at": "2030-01-01T00:00:00Z"},
    {"type": "stem", "label": "Backing Vocals", "url": "https://cdn.example/bv.wav", "url_expires_at": "2030-01-01T00:00:00Z"},
    {"type": "stem", "label": "Instrumental", "url": "https://cdn.example/i.wav", "url_expires_at": "2000-01-01T00:00:00Z"},
])


def test_stems_then_load_stem(use, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    fresh = json.loads(json.dumps(STEMS_DONE))
    fresh["outputs"][2]["url"] = "https://cdn.example/i-fresh.wav"
    fresh["outputs"][2]["url_expires_at"] = "2030-01-01T00:00:00Z"
    r = use({("GET", "songs/s1"): ok({"id": "s1", "status": "ready"}),
             ("POST", "songs/s1/stems"): lambda kw: ok({"job": job(kind="stems", jid="st1")}, 202),
             ("POST", "jobs/wait"): lambda kw: ok({"jobs": [STEMS_DONE], "all_settled": True}),
             ("GET", "jobs/st1"): lambda kw: ok(fresh)})
    out = mz.MozartStems().run("s1", 1, "twoStem", 1, 600)
    stems_json, labels, summary = out["result"]
    assert labels == "Vocals,Backing Vocals,Instrumental" and "69 credits" in summary
    kw = r.posts("songs/s1/stems")[0]
    assert kw["json"] == {"mode": "twoStem"}
    assert kw["headers"]["idempotency-key"] == mc.idempotency_key("songs/s1/stems", {"mode": "twoStem"}, 1)

    fetched = []
    monkeypatch.setattr(mz, "fetch_bytes", lambda url: fetched.append(url) or _wav_bytes())
    assert mz.MozartLoadStem().run(stems_json, "vocals")["result"][1] == "Vocals"
    # The instrumental link has expired, so the job is fetched again (free) for a fresh link.
    assert mz.MozartLoadStem().run(stems_json, "instrumental", save_file=False)["result"][1] == "Instrumental"
    assert fetched == ["https://cdn.example/v.wav", "https://cdn.example/i-fresh.wav"]
    with pytest.raises(mc.MozartError, match="It has"):
        mz.MozartLoadStem().run(stems_json, "drums", if_missing="error")
    # Default: a missing stem skips the nodes after it instead of failing the run.
    out = mz.MozartLoadStem().run(stems_json, "drums")
    assert out["result"] == ("", "") and "silent" in out["ui"]["text"][0]


def test_failed_job_reports_refund(use):
    failed = job("failed", kind="stems", jid="st1", credits_refunded=True,
                 error={"code": "x", "message": "provider down", "next_step": "try again later"})
    use({("GET", "songs/s1"): ok({"id": "s1", "status": "ready"}),
         ("POST", "songs/s1/stems"): lambda kw: ok({"job": job(kind="stems", jid="st1")}, 202),
         ("POST", "jobs/wait"): lambda kw: ok({"jobs": [failed], "all_settled": True})})
    with pytest.raises(mc.MozartError, match="refunded"):
        mz.MozartStems().run("s1", 1, "fourStem", 1, 600)


def test_midi_saves_file(use, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    done = job("succeeded", kind="midi", jid="m1",
               outputs=[{"type": "midi", "label": None, "url": "https://cdn.example/a.mid"}])
    r = use({("GET", "songs/s1"): ok({"id": "s1abcdefgh", "status": "ready", "title": "My Song"}),
             ("POST", "midi"): lambda kw: ok({"job": job(kind="midi", jid="m1")}, 202),
             ("POST", "jobs/wait"): lambda kw: ok({"jobs": [done], "all_settled": True})})
    monkeypatch.setattr(mz, "fetch_bytes", lambda url: b"MThd")
    path = mz.MozartMidi().run("s1", 1, 1, 600)["result"][0]
    assert path.endswith("My_Song_s1.mid")
    assert (tmp_path / "output" / "mozart" / "My_Song_s1.mid").read_bytes() == b"MThd"
    assert r.posts("midi")[0]["json"] == {"song_id": "s1"}


def test_account_summary(use):
    use({("GET", "me"): ok({"user": {"email": "a@b.c"}, "plan": {"name": "Build"}}),
         ("GET", "credits"): ok({"balance": 700, "available": 650, "key_daily_limit": 2000,
                                 "key_spent_today": 50,
                                 "operation_credits": [{"operation": "songs.create", "credits": 25,
                                                        "per": "request"}]})})
    text = mz.MozartAccount().run(0)["result"][0]
    assert "a@b.c" in text and "Build" in text and "650" in text and "songs.create 25/request" in text


def test_nodes_registered():
    from suno_ext.nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS
    for name in mz.NODE_CLASS_MAPPINGS:
        assert name in NODE_CLASS_MAPPINGS and name in NODE_DISPLAY_NAME_MAPPINGS
        NODE_CLASS_MAPPINGS[name].INPUT_TYPES()


def test_stems_instrumental_only_song_notes_missing_vocals(use):
    only = job("succeeded", kind="stems", jid="st2", outputs=[
        {"type": "stem", "label": "Instrumental", "url": "https://cdn.example/i.wav"}])
    use({("GET", "songs/s1"): ok({"id": "s1", "status": "ready"}),
         ("POST", "songs/s1/stems"): lambda kw: ok({"job": job(kind="stems", jid="st2")}, 202),
         ("POST", "jobs/wait"): lambda kw: ok({"jobs": [only], "all_settled": True}),
         ("GET", "jobs/st2"): lambda kw: ok(only)})
    out = mz.MozartStems().run("s1", 1, "twoStem", 1, 600)
    assert out["result"][1] == "Instrumental" and "No vocals stem" in out["result"][2]


def test_stems_uses_full_job_when_wait_reply_is_short(use):
    short = job("succeeded", kind="stems", jid="st3", outputs=[
        {"type": "stem", "label": "Instrumental", "url": "https://cdn.example/i.wav"}])
    full = job("succeeded", kind="stems", jid="st3", outputs=[
        {"type": "stem", "label": "Vocals", "url": "https://cdn.example/v.wav"},
        {"type": "stem", "label": "Instrumental", "url": "https://cdn.example/i.wav"}])
    use({("GET", "songs/s1"): ok({"id": "s1", "status": "ready"}),
         ("POST", "songs/s1/stems"): lambda kw: ok({"job": job(kind="stems", jid="st3")}, 202),
         ("POST", "jobs/wait"): lambda kw: ok({"jobs": [short], "all_settled": True}),
         ("GET", "jobs/st3"): lambda kw: ok(full)})
    assert mz.MozartStems().run("s1", 1, "twoStem", 1, 600)["result"][1] == "Vocals,Instrumental"
