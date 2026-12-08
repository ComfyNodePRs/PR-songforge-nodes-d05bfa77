import io
import wave

import numpy as np
import pytest

from suno_ext import generate as g


class FakeClient:
    def __init__(self, replies):
        self.replies = replies  # name -> list of results (popped) or callable
        self.calls = []

    def call_tool(self, name, args=None):
        self.calls.append((name, args))
        r = self.replies[name]
        return r(args) if callable(r) else r.pop(0)


def test_idempotency_key_stable_and_run_sensitive():
    a = g.idempotency_key({"description": "x"}, 1)
    assert a == g.idempotency_key({"description": "x"}, 1)
    assert a != g.idempotency_key({"description": "x"}, 2)
    assert a != g.idempotency_key({"description": "y"}, 1)
    assert 1 <= len(a) <= 255


def test_extract_clip_ids_shapes():
    assert g.extract_clip_ids({"clip_ids": ["a", "b"]}) == ["a", "b"]
    assert g.extract_clip_ids({"clips": [{"id": "a"}, {"id": "b"}]}) == ["a", "b"]
    assert g.extract_clip_ids({"id": "a"}) == ["a"]
    with pytest.raises(g.SunoError):
        g.extract_clip_ids({"status": "queued"})


def test_generate_simple_sends_simple_mode(monkeypatch):
    fc = FakeClient({"audio-create": lambda a: {"clip_ids": ["c1", "c2"]}})
    monkeypatch.setattr(g, "shared_client", lambda: fc)
    out = g.SunoGenerateSimple().run("lofi rain", False, 3, model="", duration_seconds=60)
    ids, first, second, _ = out["result"]
    assert (ids, first, second) == ("c1,c2", "c1", "c2")
    args = fc.calls[0][1]
    assert args["description"] == "lofi rain" and args["duration"] == 60
    assert "style" not in args and "lyrics" not in args
    assert args["idempotency_key"] == g.idempotency_key({k: v for k, v in args.items() if k != "idempotency_key"}, 3)


def test_generate_rejects_bad_duration(monkeypatch):
    monkeypatch.setattr(g, "shared_client", lambda: None)
    with pytest.raises(g.SunoError):
        g.SunoGenerateSimple().run("x", False, 1, duration_seconds=5)


def test_wait_polls_until_complete():
    replies = [{"clips": [{"id": "a", "status": "queued"}, {"id": "b", "status": "streaming"}]},
               {"clips": [{"id": "a", "status": "complete"}, {"id": "b", "status": "complete"}]}]
    fc = FakeClient({"audio-wait": replies})
    clips = g.wait_for_clips(["a", "b"], "complete", 60, client=fc, sleep=lambda s: None)
    assert [c["status"] for c in clips] == ["complete", "complete"]
    assert fc.calls[0][1] == {"until": "complete", "ids": ["a", "b"]}


def test_wait_single_id_uses_id():
    fc = FakeClient({"audio-wait": [{"id": "a", "status": "streaming"}]})
    g.wait_for_clips(["a"], "playable", 60, client=fc, sleep=lambda s: None)
    assert fc.calls[0][1] == {"until": "playable", "id": "a"}


def test_find_audio_url():
    assert g.find_audio_url({"audio_url": "https://cdn1.suno.ai/a.mp3"}) == "https://cdn1.suno.ai/a.mp3"
    assert g.find_audio_url({"url": "https://x/page"}) is None
    assert g.find_audio_url({"url": "https://x/a.wav"}) == "https://x/a.wav"
    assert g.find_audio_url({"audio_url": "http://insecure/a.mp3"}) is None


def _wav_bytes(sr=8000, n=800):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.random.randint(-1000, 1000, (n, 2)).astype("<i2")).tobytes())
    return buf.getvalue()


def test_decode_audio_shape():
    out = g.decode_audio(_wav_bytes())
    assert out["sample_rate"] == 8000
    wf = out["waveform"]
    assert tuple(wf.shape) == (1, 2, 800)
    assert float(abs(wf).max()) <= 1.0


def test_load_audio_requires_credit_approval(monkeypatch):
    fc = FakeClient({
        "audio-wait": lambda a: {"id": "a", "status": "complete", "title": "T"},
        "audio-download": lambda a: {"status": "requires_credit"} if not a.get("confirm")
        else {"url": "https://cdn.example/a.wav"},
    })
    monkeypatch.setattr(g, "shared_client", lambda: fc)
    with pytest.raises(g.SunoError, match="download credit"):
        g.SunoLoadAudio().run("a", "wav", False)
    monkeypatch.setattr(g, "fetch_bytes", lambda url: _wav_bytes())
    out = g.SunoLoadAudio().run("a", "wav", True, save_file=False)
    audio, title = out["result"]
    assert title == "T" and audio["sample_rate"] == 8000
    assert fc.calls[-1] == ("audio-download", {"id": "a", "format": "wav", "confirm": True})


def test_load_audio_prefers_free_audio_url(monkeypatch):
    fc = FakeClient({"audio-wait": lambda a: {"id": "a", "status": "complete",
                                              "audio_url": "https://cdn1.suno.ai/a.mp3"}})
    monkeypatch.setattr(g, "shared_client", lambda: fc)
    seen = []
    monkeypatch.setattr(g, "fetch_bytes", lambda url: seen.append(url) or _wav_bytes())
    g.SunoLoadAudio().run("a", "mp3", False, save_file=False)
    assert seen == ["https://cdn1.suno.ai/a.mp3"]
    assert all(name != "audio-download" for name, _ in fc.calls)


def test_extract_clip_ids_from_text_fallback():
    t = {"text": "made 2 songs: 9d4a5942-d46c-4735-9f81-44ef72694b9d, ad533501-8335-43e8-b6c1-05e211374003"}
    assert g.extract_clip_ids(t) == ["9d4a5942-d46c-4735-9f81-44ef72694b9d", "ad533501-8335-43e8-b6c1-05e211374003"]


def test_load_audio_picks_song_and_saves(monkeypatch, tmp_path):
    fc = FakeClient({"audio-wait": lambda a: {"id": a.get("id") or a["ids"][0], "status": "complete",
                                              "title": "Neon Drive",
                                              "audio_url": "https://cdn1.suno.ai/x.mp3"}})
    monkeypatch.setattr(g, "shared_client", lambda: fc)
    monkeypatch.setattr(g, "fetch_bytes", lambda url: _wav_bytes())
    monkeypatch.chdir(tmp_path)
    out = g.SunoLoadAudio().run("11111111-aaaa,22222222-bbbb", "mp3", False, song=2)
    ref = out["ui"]["audio"][0]
    assert ref["subfolder"] == "suno" and ref["filename"] == "Neon_Drive_11111111-2.wav"
    assert (tmp_path / "output" / "suno" / ref["filename"]).exists()


def test_load_audio_mp3_asks_retrieve_before_paid_download(monkeypatch):
    fc = FakeClient({
        "audio-wait": lambda a: {"id": "a", "status": "complete", "title": "T"},
        "audio-retrieve": lambda a: {"id": "a", "audio_url": "https://cdn1.suno.ai/a.mp3"},
    })
    monkeypatch.setattr(g, "shared_client", lambda: fc)
    seen = []
    monkeypatch.setattr(g, "fetch_bytes", lambda url: seen.append(url) or _wav_bytes())
    g.SunoLoadAudio().run("a", "mp3", False, save_file=False)
    assert seen == ["https://cdn1.suno.ai/a.mp3"]
    assert all(name != "audio-download" for name, _ in fc.calls)


def test_paid_nodes_default_to_fixed_run_number():
    from suno_ext import custom, remix
    for node in (g.SunoGenerateSimple, custom.SunoGenerateCustom, remix.SunoExtend, remix.SunoCover,
                 remix.SunoStems):
        spec = node.INPUT_TYPES()["required"]["run_number"]
        assert spec[1]["control_after_generate"] == "fixed", node.__name__


def test_duration_options_only_with_duration(monkeypatch):
    fc = FakeClient({"audio-create": lambda a: {"clip_ids": ["c1", "c2"]}})
    monkeypatch.setattr(g, "shared_client", lambda: fc)
    g.SunoGenerateSimple().run("x", False, 1, duration_seconds=20, duration_strict="off")
    args = fc.calls[-1][1]
    assert args["duration_strict"] is False and "duration_guidance" not in args
    g.SunoGenerateSimple().run("x", False, 1, duration_strict="off", duration_guidance="on")
    assert "duration_strict" not in fc.calls[-1][1] and "duration_guidance" not in fc.calls[-1][1]
    # 'auto' sends nothing, so keys of earlier runs stay the same
    g.SunoGenerateSimple().run("x", False, 1, duration_seconds=20)
    assert fc.calls[-1][1]["idempotency_key"] == g.idempotency_key({"instrumental": False, "description": "x",
                                                                      "duration": 20}, 1)


def test_dry_run_creates_nothing(monkeypatch):
    fc = FakeClient({"account-usage": lambda a: {"credits_left": 7}})
    monkeypatch.setattr(g, "shared_client", lambda: fc)
    out = g.SunoGenerateSimple().run("lofi rain", False, 1, dry_run=True)
    assert [c[0] for c in fc.calls] == ["account-usage"]
    assert "about 10 credits" in out["ui"]["text"][0] and "not enough" in out["ui"]["text"][0]
    assert out["result"][:3] == ("", "", "")
    with pytest.raises(g.SunoError):  # inputs are still checked
        g.SunoGenerateSimple().run("", False, 1, dry_run=True)


def test_model_checked_against_plan_and_identity_rules(monkeypatch):
    fc = FakeClient({"audio-create": lambda a: {"clip_ids": ["c1", "c2"]}})
    monkeypatch.setattr(g, "shared_client", lambda: fc)
    g.remember_models({"plan": "pro", "allowed_models": ["v5", "v5.5"]})
    with pytest.raises(g.SunoError, match="isn't on your plan"):
        g.SunoGenerateSimple().run("x", False, 1, model="v9")
    assert fc.calls == []  # caught before anything is sent
    with pytest.raises(g.SunoError, match="not both"):
        g.SunoGenerateSimple().run("x", False, 1, model="v5", custom_model_id="cm1")
    g.SunoGenerateSimple().run("x", False, 1, voice_id="vo1", custom_model_id="cm1")
    args = fc.calls[-1][1]
    assert args["voice_id"] == "vo1" and args["custom_model_id"] == "cm1"


def test_custom_max_mode_and_audio_influence(monkeypatch):
    from suno_ext import custom
    fc = FakeClient({"audio-create": lambda a: {"clip_ids": ["c1", "c2"]}})
    monkeypatch.setattr(g, "shared_client", lambda: fc)
    with pytest.raises(g.SunoError, match="voice"):
        custom.SunoGenerateCustom().run("[Verse]\nla", "pop", "", False, 1, audio_influence=0.5)
    custom.SunoGenerateCustom().run("[Verse]\nla", "pop", "", False, 1, max_mode=True, audio_influence=0.5,
                                    voice_id="vo1")
    args = fc.calls[-1][1]
    assert args["max_mode"] is True and args["controls"] == {"audio_influence": 0.5}
