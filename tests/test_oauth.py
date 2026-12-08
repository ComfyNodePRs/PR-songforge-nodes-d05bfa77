import base64
import hashlib
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlparse

import pytest

from suno_ext import oauth, storage
from fakes import FakeHTTP, FakeResponse

AS_META = {
    "issuer": "https://auth.example/oauth",
    "authorization_endpoint": "https://auth.example/oauth/authorize/",
    "token_endpoint": "https://auth.example/oauth/token/",
    "registration_endpoint": "https://auth.example/oauth/register/",
}


@pytest.fixture(autouse=True)
def tmp_config(tmp_path, monkeypatch):
    monkeypatch.setenv("SUNO_EXT_CONFIG_DIR", str(tmp_path))
    yield tmp_path


def test_pkce_s256():
    verifier, challenge = oauth.make_pkce()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert challenge == expected
    assert 43 <= len(verifier) <= 128


def test_discover_follows_resource_metadata():
    http = FakeHTTP()
    http.on_get(oauth.RESOURCE_METADATA_URL, FakeResponse(200, {"authorization_servers": ["https://auth.example/oauth"]}))
    http.on_get("https://auth.example/.well-known/oauth-authorization-server/oauth", FakeResponse(200, AS_META))
    assert oauth.discover(http)["token_endpoint"] == AS_META["token_endpoint"]
    assert storage.load()["auth_server"]["issuer"] == AS_META["issuer"]


def test_register_once_per_redirect():
    http = FakeHTTP()
    http.on_post(AS_META["registration_endpoint"], FakeResponse(201, {"client_id": "cid-1"}))
    assert oauth.ensure_client(AS_META, 8765, http) == "cid-1"
    assert oauth.ensure_client(AS_META, 8765, http) == "cid-1"
    assert len(http.posts) == 1
    body = http.posts[0][1]["json"]
    assert body["redirect_uris"] == ["http://localhost:8765/callback"]
    assert body["token_endpoint_auth_method"] == "none"
    http.on_post(AS_META["registration_endpoint"], FakeResponse(201, {"client_id": "cid-2"}))
    assert oauth.ensure_client(AS_META, 9999, http) == "cid-2"


def test_access_token_refreshes_when_expired():
    storage.save({
        "auth_server": AS_META,
        "client": {"client_id": "cid"},
        "tokens": {"access_token": "old", "refresh_token": "r1", "expires_at": int(time.time()) - 5},
    })
    http = FakeHTTP()
    http.on_post(AS_META["token_endpoint"], FakeResponse(200, {"access_token": "new", "expires_in": 3600}))
    assert oauth.access_token(http) == "new"
    form = http.posts[0][1]["data"]
    assert form["grant_type"] == "refresh_token" and form["refresh_token"] == "r1"
    assert form["resource"] == oauth.MCP_URL
    # refresh token kept when the server does not rotate it
    assert storage.load()["tokens"]["refresh_token"] == "r1"


def test_not_signed_in():
    with pytest.raises(oauth.AuthError):
        oauth.access_token()


def test_full_browser_login_flow():
    storage.save({"auth_server": AS_META})
    http = FakeHTTP()
    http.on_post(AS_META["registration_endpoint"], FakeResponse(201, {"client_id": "cid"}))
    http.on_post(AS_META["token_endpoint"], FakeResponse(200, {
        "access_token": "AT", "refresh_token": "RT", "expires_in": 3600}))
    opened = []
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    attempt = oauth.start_login(session=http, port=port, opener=opened.append)
    url = urlparse(opened[0])
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert q["code_challenge_method"] == "S256" and q["client_id"] == "cid"
    assert q["redirect_uri"] == f"http://localhost:{port}/callback"
    # Simulate Suno redirecting the browser back
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/callback?code=abc&state={q['state']}") as r:
        assert b"connected" in r.read()
    tokens = attempt.wait(5, session=http)
    assert tokens["access_token"] == "AT"
    form = http.posts[-1][1]["data"]
    assert form["code"] == "abc" and form["code_verifier"] == attempt.verifier
    assert oauth.status()["signed_in"]


def test_redirect_host_override(monkeypatch):
    monkeypatch.setenv("SUNO_OAUTH_HOST", "127.0.0.1")
    assert oauth.redirect_uri(1234) == "http://127.0.0.1:1234/callback"
    monkeypatch.setenv("SUNO_OAUTH_HOST", "evil.example")
    assert oauth.redirect_uri(1234) == "http://localhost:1234/callback"


def test_login_ignores_wrong_state_and_keeps_waiting():
    storage.save({"auth_server": AS_META, "client": {
        "client_id": "cid", "redirect_uri": None, "issuer": AS_META["issuer"]}})
    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    http = FakeHTTP()
    http.on_post(AS_META["registration_endpoint"], FakeResponse(201, {"client_id": "cid"}))
    attempt = oauth.start_login(session=http, port=port, opener=lambda u: None)
    with pytest.raises(urllib.error.HTTPError):  # answered 400, not taken as our login
        urllib.request.urlopen(f"http://127.0.0.1:{port}/callback?code=abc&state=wrong").read()
    assert not attempt.done.is_set()
    http.on_post(AS_META["token_endpoint"], FakeResponse(200, {"access_token": "AT", "refresh_token": "RT"}))
    urllib.request.urlopen(f"http://127.0.0.1:{port}/callback?code=good&state={attempt.state}").read()
    attempt.wait(5, session=http)
    assert http.posts[-1][1]["data"]["code"] == "good" and "pending_login" not in storage.load()


def test_finish_with_pasted_url():
    storage.save({"auth_server": AS_META, "pending_login": {
        "client_id": "cid", "verifier": "v", "state": "S", "port": 8765}})
    http = FakeHTTP()
    http.on_post(AS_META["token_endpoint"], FakeResponse(200, {"access_token": "AT", "refresh_token": "RT"}))
    with pytest.raises(oauth.AuthError, match="older sign-in"):
        oauth.finish_with_pasted("http://localhost:8765/callback?code=c&state=OTHER", http)
    oauth.finish_with_pasted("http://localhost:8765/callback?code=c&state=S", http)
    assert http.posts[-1][1]["data"]["code"] == "c"
    assert oauth.status()["signed_in"] and "pending_login" not in storage.load()


def test_sign_in_node_skips_login_when_token_works(monkeypatch):
    from suno_ext import nodes, oauth
    monkeypatch.setattr(oauth, "access_token", lambda *a, **k: "tok")
    monkeypatch.setattr(oauth, "status", lambda: {"signed_in": True})
    monkeypatch.setattr(nodes, "_status_text", lambda: "ok")
    def boom(**_):
        raise AssertionError("should not start a login")
    monkeypatch.setattr(oauth, "start_login", boom)
    out = nodes.SunoSignIn().run("sign in", True, 180)
    assert out["result"] == ("ok", True)


def test_mozart_login_uses_its_own_file_scopes_and_resource():
    p = oauth.MOZART
    storage.save({"auth_server": AS_META}, file=p.cred_file)
    http = FakeHTTP()
    http.on_post(AS_META["registration_endpoint"], FakeResponse(201, {"client_id": "mcid"}))
    http.on_post(AS_META["token_endpoint"], FakeResponse(200, {
        "access_token": "MAT", "refresh_token": "MRT", "expires_in": 3600}))
    opened = []
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    attempt = oauth.start_login(session=http, port=port, opener=opened.append, p=p)
    q = {k: v[0] for k, v in parse_qs(urlparse(opened[0]).query).items()}
    assert q["resource"] == "https://api.mozartai.com/mcp" and "credits:spend" in q["scope"]
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/callback?code=abc&state={q['state']}") as r:
        assert b"Mozart is connected" in r.read()
    attempt.wait(5, session=http)
    assert oauth.access_token(p=p) == "MAT"
    assert not oauth.status()["signed_in"]  # Suno's sign-in is untouched


def test_registration_retries_with_fewer_fields_and_reports_reason():
    http = FakeHTTP()
    bodies = []

    def reply(url, kw):
        bodies.append(kw["json"])
        if "scope" in kw["json"]:
            return FakeResponse(400, {"error": "invalid_client_metadata", "error_description": "bad scope"})
        return FakeResponse(201, {"client_id": "cid2"})

    http.on_post(AS_META["registration_endpoint"], reply)
    assert oauth.ensure_client(AS_META, 8765, http, p=oauth.MOZART) == "cid2"
    assert len(bodies) == 2 and "scope" not in bodies[1]

    http2 = FakeHTTP()
    http2.on_post(AS_META["registration_endpoint"], FakeResponse(400, {"error": "invalid_redirect_uri"}))
    storage.clear_tokens(oauth.MOZART.cred_file)
    storage.remove("client", file=oauth.MOZART.cred_file)
    with pytest.raises(oauth.AuthError, match="invalid_redirect_uri"):
        oauth.ensure_client(AS_META, 8765, http2, p=oauth.MOZART)
    assert len(http2.posts) == 3


def test_mozart_client_name_does_not_claim_to_be_mozart():
    assert "mozart" not in oauth.MOZART.client_name.lower()
