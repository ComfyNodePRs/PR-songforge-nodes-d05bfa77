import io
import wave

import numpy as np
import pytest

from fakes import FakeResponse
from suno_ext import mozart as mz
from suno_ext import mozart_client as mc
from suno_ext import mozart_upload as mu
from test_mozart import Router, job, ok

AUDIO = {"waveform": np.zeros((1, 2, 4410), dtype=np.float32) + 0.5, "sample_rate": 44100}


@pytest.fixture
def use(monkeypatch):
    def _use(routes):
        r = Router(routes)
        make = lambda: mc.MozartClient("mz_test_key_123456", http=r, sleep=lambda s: None)  # noqa: E731
        monkeypatch.setattr(mz, "client", make)
        monkeypatch.setattr(mu, "client", make)
        return r
    return _use


class PutTarget:
    def __init__(self, status=200):
        self.calls, self.status = [], status

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        return FakeResponse(self.status, {})


def test_audio_to_wav_roundtrip():
    data = mu.audio_to_wav(AUDIO)
    with wave.open(io.BytesIO(data)) as w:
        assert (w.getnchannels(), w.getframerate(), w.getnframes()) == (2, 44100, 4410)
        frames = np.frombuffer(w.readframes(1), dtype="<i2")
    assert frames[0] == int(0.5 * 32767)


def test_upload_sends_file_and_outputs_source_id(use, monkeypatch):
    put = PutTarget()
    real = mu.send_file
    monkeypatch.setattr(mu, "send_file", lambda up, data: real(up, data, put))
    r = use({("POST", "uploads"): lambda kw: ok({"id": "up1", "object": "upload", "status": "awaiting_file",
                                                "upload_url": "https://storage.example/u?sig=1",
                                                "upload_method": "PUT",
                                                "upload_headers": {"Content-Type": "application/octet-stream",
                                                                   "x-goog-if-generation-match": "0"}}, 201),
             ("GET", "uploads/up1"): [ok({"id": "up1", "status": "processing"}),
                                      ok({"id": "up1", "status": "ready", "duration_seconds": 0.1})]})
    out = mu.MozartUpload().run("cover", 600, audio=AUDIO, title="my take")
    assert out["result"][0] == "upload:up1"
    body = r.posts("uploads")[0]["json"]
    assert body["purpose"] == "cover" and body["filename"] == "my take.wav" and body["content_type"] == "audio/wav"
    assert body["size_bytes"] == len(mu.audio_to_wav(AUDIO))
    method, url, kw = put.calls[0]
    assert method == "PUT" and url == "https://storage.example/u?sig=1"
    assert kw["headers"] == {"Content-Type": "application/octet-stream", "x-goog-if-generation-match": "0"}
    assert "Authorization" not in kw["headers"] and kw["data"][:4] == b"RIFF"
    # Same audio, same key: Mozart replays the upload instead of a new one.
    key1 = r.posts("uploads")[0]["headers"]["idempotency-key"]
    assert key1 == mc.idempotency_key("uploads", {**body, "sha256": __import__("hashlib").sha256(
        mu.audio_to_wav(AUDIO)).hexdigest()}, 1)


def test_upload_replayed_ready_does_not_send_again(use, monkeypatch):
    sent = []
    monkeypatch.setattr(mu, "send_file", lambda up, data: sent.append(1))
    use({("POST", "uploads"): lambda kw: ok({"id": "up1", "status": "ready"}, 201),
         ("GET", "uploads/up1"): ok({"id": "up1", "status": "ready"})})
    assert mu.MozartUpload().run("midi", 600, audio=AUDIO)["result"][0] == "upload:up1"
    assert sent == []


def test_upload_from_file_path(use, monkeypatch, tmp_path):
    f = tmp_path / "take.mp3"
    f.write_bytes(b"ID3fake")
    monkeypatch.setattr(mu, "send_file", lambda up, data: None)
    r = use({("POST", "uploads"): lambda kw: ok({"id": "up2", "status": "awaiting_file",
                                                "upload_url": "https://s.example/x"}, 201),
             ("GET", "uploads/up2"): ok({"id": "up2", "status": "ready"})})
    mu.MozartUpload().run("midi", 600, file_path=str(f))
    assert r.posts("uploads")[0]["json"]["content_type"] == "audio/mpeg"
    with pytest.raises(mc.MozartError, match="isn't an audio type"):
        (tmp_path / "notes.txt").write_text("x")
        mu.MozartUpload().run("midi", 600, file_path=str(tmp_path / "notes.txt"))
    with pytest.raises(mc.MozartError, match="Connect audio"):
        mu.MozartUpload().run("midi", 600)


def test_send_file_errors_are_readable():
    with pytest.raises(mc.MozartError, match="HTTP 403"):
        mu.send_file({"upload_url": "https://s.example/x", "upload_method": "PUT"}, b"x", PutTarget(403))
    with pytest.raises(mc.MozartError, match="no usable upload link"):
        mu.send_file({"upload_url": "http://insecure"}, b"x", PutTarget())


def test_cover_of_upload_needs_lyrics_or_instrumental(use):
    r = use({("GET", "uploads/up1"): ok({"id": "up1", "status": "ready"}),
             ("POST", "covers"): lambda kw: ok({"job": job(kind="cover", jid="c1")}, 202)})
    with pytest.raises(mc.MozartError, match="needs lyrics"):
        mz.MozartCover().run("upload:up1", 1, "jazz", 1)
    mz.MozartCover().run("upload:up1", 1, "jazz", 1, instrumental=True)
    body = r.posts("covers")[0]["json"]
    assert body["source_upload_id"] == "up1" and "source_song_id" not in body


def test_edit_section_of_upload_checks_upload_length(use):
    r = use({("GET", "uploads/up1"): ok({"id": "up1", "status": "ready", "duration_seconds": 40}),
             ("POST", "inpaints"): lambda kw: ok({"job": job(kind="inpaint", jid="i1")}, 202)})
    with pytest.raises(mc.MozartError, match="past the song"):
        mz.MozartEditSection().run("upload:up1", 1, 30.0, 45.0, 1, lyrics="new words")
    mz.MozartEditSection().run("upload:up1", 1, 10.0, 20.0, 1, lyrics="new words", max_credits=0)
    assert r.posts("inpaints")[0]["json"]["source_upload_id"] == "up1"


def test_midi_of_upload(use, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    done = job("succeeded", kind="midi", jid="m1", outputs=[{"type": "midi", "url": "https://cdn.example/a.mid"}])
    r = use({("GET", "uploads/up1"): ok({"id": "up1", "status": "ready", "filename": "my take.wav"}),
             ("POST", "midi"): lambda kw: ok({"job": job(kind="midi", jid="m1")}, 202),
             ("POST", "jobs/wait"): lambda kw: ok({"jobs": [done], "all_settled": True})})
    monkeypatch.setattr(mz, "fetch_bytes", lambda url: b"MThd")
    path = mz.MozartMidi().run("upload:up1", 1, 1, 600)["result"][0]
    assert r.posts("midi")[0]["json"] == {"upload_id": "up1"} and path.endswith("my_take_up1.mid")


def test_library_only_nodes_refuse_uploads(use):
    use({})
    with pytest.raises(mc.MozartError, match="not an uploaded file"):
        mz.MozartStems().run("upload:up1", 1, "twoStem", 1, 600)
    with pytest.raises(mc.MozartError, match="not an uploaded file"):
        mz.MozartLoadAudio().run("upload:up1", "mp3")


def test_awaiting_upload_is_reported(use):
    use({("GET", "uploads/up1"): ok({"id": "up1", "status": "awaiting_file"})})
    with pytest.raises(mc.MozartError, match="no file yet"):
        mz.MozartCover().run("upload:up1", 1, "jazz", 1, instrumental=True)
