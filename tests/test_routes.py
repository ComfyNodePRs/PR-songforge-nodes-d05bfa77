import threading

from suno_ext import oauth, routes


class FakeAttempt:
    def __init__(self):
        self.auth_url = "https://auth/x"
        self.release = threading.Event()

    def wait(self, timeout):
        self.release.wait(5)
        raise oauth.AuthError("Timed out")


def test_begin_sign_in_runs_in_background(monkeypatch):
    monkeypatch.setattr(oauth, "access_token", lambda: (_ for _ in ()).throw(oauth.AuthError("no")))
    att = FakeAttempt()
    out = routes.begin_sign_in(starter=lambda open_browser: att)
    assert out == {"auth_url": "https://auth/x"} and routes.status_payload()["sign_in_running"]
    assert "already waiting" in routes.begin_sign_in(starter=lambda open_browser: att)["error"]
    att.release.set()
    for _ in range(100):
        if not routes.status_payload()["sign_in_running"]:
            break
        threading.Event().wait(0.02)
    st = routes.status_payload()
    assert not st["sign_in_running"] and st["last_error"] == "Timed out"


def test_begin_sign_in_skips_when_token_works(monkeypatch):
    monkeypatch.setattr(oauth, "access_token", lambda: "tok")
    assert routes.begin_sign_in() == {"signed_in": True}
