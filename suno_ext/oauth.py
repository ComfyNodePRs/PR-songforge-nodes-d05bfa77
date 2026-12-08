"""OAuth 2.1 sign-in for Suno's MCP server.

Flow (per the MCP authorization spec):
1. Discover the authorization server from the resource's
   ``/.well-known/oauth-protected-resource`` document.
2. Read the authorization server metadata.
3. Register this extension as a public client (dynamic client registration)
   with a loopback redirect URI, once, and remember the client_id.
4. Authorization code + PKCE (S256) in the user's browser; a tiny loopback
   HTTP server on localhost (127.0.0.1 and ::1) receives the code.
5. Exchange the code for tokens; refresh them automatically later.
"""

from __future__ import annotations

import base64
import os
import hashlib
import secrets
import socket
import threading
import time
import webbrowser
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from . import storage

MCP_URL = "https://api.suno.com/mcp"
RESOURCE_METADATA_URL = "https://api.suno.com/.well-known/oauth-protected-resource/mcp"
SCOPES = (
    "api:v0 credits:spend download library:read library:search "
    "library:write offline_access profile:read"
)
CLIENT_NAME = "ComfyUI Suno Extension"
DEFAULT_PORT = 8765
REFRESH_MARGIN_S = 120
HTTP_TIMEOUT = (10, 30)


class AuthError(RuntimeError):
    """Sign-in problem; message is safe to show (never contains tokens)."""


@dataclass(frozen=True)
class Provider:
    """One MCP service that signs in with OAuth (Suno, Mozart). Every function below takes
    ``p`` and defaults to Suno, so existing callers keep working."""
    name: str
    mcp_url: str
    resource_metadata_url: str
    scopes: str
    client_name: str
    cred_file: str
    sign_in_node: str


SUNO = Provider("Suno", MCP_URL, RESOURCE_METADATA_URL, SCOPES, CLIENT_NAME, storage.FILE_NAME, "Suno Sign In")
MOZART = Provider(
    "Mozart",
    "https://api.mozartai.com/mcp",
    "https://api.mozartai.com/.well-known/oauth-protected-resource",
    "account:read library:read library:write generate credits:spend download uploads:write",
    "ComfyUI Music Nodes",  # Mozart refuses names that contain "Mozart"
    "mozart_mcp.json",
    "Mozart Sign In",
)


def redirect_port() -> int:
    try:
        return int(os.environ.get("SUNO_OAUTH_PORT", DEFAULT_PORT))
    except ValueError:
        return DEFAULT_PORT


def redirect_host() -> str:
    host = os.environ.get("SUNO_OAUTH_HOST", "localhost").strip()
    return host if host in ("localhost", "127.0.0.1") else "localhost"


def redirect_uri(port: int | None = None) -> str:
    return f"http://{redirect_host()}:{port or redirect_port()}/callback"


# ---------------------------------------------------------------- discovery

def discover(session: requests.Session | None = None, p: Provider = SUNO) -> dict[str, Any]:
    """Return authorization server metadata (cached in credentials.json)."""
    http = session or requests
    try:
        res = http.get(p.resource_metadata_url, timeout=HTTP_TIMEOUT)
        res.raise_for_status()
        resource_meta = res.json()
        issuer = resource_meta["authorization_servers"][0].rstrip("/")
        parsed = urlparse(issuer)
        candidates = [
            f"{parsed.scheme}://{parsed.netloc}/.well-known/oauth-authorization-server{parsed.path}",
            f"{parsed.scheme}://{parsed.netloc}/.well-known/openid-configuration{parsed.path}",
            f"{issuer}/.well-known/oauth-authorization-server",
            f"{issuer}/.well-known/openid-configuration",
        ]
        for url in candidates:
            meta_res = http.get(url, timeout=HTTP_TIMEOUT)
            if meta_res.status_code == 200:
                meta = meta_res.json()
                if meta.get("authorization_endpoint") and meta.get("token_endpoint"):
                    storage.update(p.cred_file, auth_server=meta)
                    return meta
    except (requests.RequestException, ValueError, KeyError, IndexError) as exc:
        raise AuthError(f"Could not discover {p.name}'s sign-in server ({type(exc).__name__}).") from None
    raise AuthError(f"{p.name}'s sign-in server metadata was not found.")


def auth_server(session: requests.Session | None = None, p: Provider = SUNO) -> dict[str, Any]:
    meta = storage.load(p.cred_file).get("auth_server")
    if isinstance(meta, dict) and meta.get("token_endpoint"):
        return meta
    return discover(session, p)


# ------------------------------------------------------- client registration

def _error_text(res: Any) -> str:
    """The server's own reason for a refusal, short and without any secrets we sent."""
    try:
        body = res.json()
    except Exception:
        return (getattr(res, "text", "") or "no details").strip()[:300]
    if isinstance(body, dict):
        parts = [str(body.get(k)) for k in ("error", "error_description", "message", "detail") if body.get(k)]
        if parts:
            return " - ".join(parts)[:300]
    return str(body)[:300]


def ensure_client(meta: dict[str, Any], port: int, session: requests.Session | None = None,
                  p: Provider = SUNO) -> str:
    """Return a client_id registered for this redirect URI, registering if needed."""
    uri = redirect_uri(port)
    client = storage.load(p.cred_file).get("client") or {}
    if client.get("client_id") and client.get("redirect_uri") == uri and client.get("issuer") == meta.get("issuer"):
        return client["client_id"]
    endpoint = meta.get("registration_endpoint")
    if not endpoint:
        raise AuthError(f"{p.name}'s sign-in server does not allow app registration.")
    http = session or requests
    payload = {
        "client_name": p.client_name,
        "redirect_uris": [uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": p.scopes,
    }
    # Servers differ in what they accept, so a refused registration is retried with less:
    # first without scope, then with only the name and redirect address.
    attempts = [payload, {k: v for k, v in payload.items() if k != "scope"},
                {"client_name": p.client_name, "redirect_uris": [uri]}]
    reasons = []
    res = None
    for body in attempts:
        try:
            res = http.post(endpoint, json=body, timeout=HTTP_TIMEOUT)
        except requests.RequestException as exc:
            raise AuthError(f"App registration with {p.name} failed ({type(exc).__name__}).") from None
        if res.status_code in (200, 201):
            break
        reason = _error_text(res)
        reasons.append(f"HTTP {res.status_code}: {reason}")
        print(f"[{p.name}] App registration refused (HTTP {res.status_code}) for fields "
              f"{sorted(body)}: {reason}")
        if res.status_code != 400:
            break
    if res is None or res.status_code not in (200, 201):
        hint = ""
        if "redirect" in " ".join(reasons).lower():
            hint = (f" Redirect address sent: {uri}. Set SUNO_OAUTH_HOST=127.0.0.1 and restart "
                    "ComfyUI to try the other loopback form.")
        raise AuthError(f"{p.name} refused app registration ({'; '.join(dict.fromkeys(reasons))[:600]}).{hint}")
    data = res.json()
    client_id = data.get("client_id")
    if not client_id:
        raise AuthError(f"{p.name}'s registration response had no client_id.")
    storage.update(p.cred_file, client={
        "client_id": client_id,
        "redirect_uri": uri,
        "issuer": meta.get("issuer"),
        "registered_at": int(time.time()),
    })
    storage.clear_tokens(p.cred_file)
    return client_id


# --------------------------------------------------------------------- PKCE

def make_pkce() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


# ------------------------------------------------------------ token storage

def _store_tokens(body: dict[str, Any], previous_refresh: str | None = None, p: Provider = SUNO) -> dict[str, Any]:
    access = body.get("access_token")
    if not access:
        raise AuthError(f"{p.name}'s token response had no access token.")
    expires_in = body.get("expires_in")
    tokens = {
        "access_token": access,
        "refresh_token": body.get("refresh_token") or previous_refresh,
        "token_type": body.get("token_type", "Bearer"),
        "scope": body.get("scope", p.scopes),
        "expires_at": int(time.time()) + int(expires_in) if expires_in else None,
        "obtained_at": int(time.time()),
    }
    storage.update(p.cred_file, tokens=tokens)
    return tokens


def _token_request(meta: dict[str, Any], form: dict[str, str], session: requests.Session | None,
                   p: Provider = SUNO) -> dict[str, Any]:
    http = session or requests
    try:
        res = http.post(
            meta["token_endpoint"],
            data=form,
            headers={"Accept": "application/json"},
            timeout=HTTP_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise AuthError(f"Token request to {p.name} failed ({type(exc).__name__}).") from None
    if res.status_code != 200:
        raise AuthError(f"{p.name} rejected the token request (HTTP {res.status_code}). Sign in again.")
    try:
        return res.json()
    except ValueError:
        raise AuthError(f"{p.name} returned an invalid token response.") from None


def exchange_code(code: str, verifier: str, client_id: str, port: int,
                  session: requests.Session | None = None, p: Provider = SUNO) -> dict[str, Any]:
    meta = auth_server(session, p)
    body = _token_request(meta, {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri(port),
        "client_id": client_id,
        "code_verifier": verifier,
        "resource": p.mcp_url,
    }, session, p)
    tokens = _store_tokens(body, p=p)
    storage.remove("pending_login", file=p.cred_file)  # the PKCE verifier is no longer needed
    return tokens


def refresh(session: requests.Session | None = None, p: Provider = SUNO) -> dict[str, Any]:
    data = storage.load(p.cred_file)
    tokens = data.get("tokens") or {}
    client = data.get("client") or {}
    if not tokens.get("refresh_token") or not client.get("client_id"):
        raise AuthError(f"Not signed in to {p.name}. Run the '{p.sign_in_node}' node.")
    meta = auth_server(session, p)
    body = _token_request(meta, {
        "grant_type": "refresh_token",
        "refresh_token": tokens["refresh_token"],
        "client_id": client["client_id"],
        "resource": p.mcp_url,
    }, session, p)
    return _store_tokens(body, previous_refresh=tokens["refresh_token"], p=p)


def access_token(session: requests.Session | None = None, force_refresh: bool = False,
                 p: Provider = SUNO) -> str:
    """Return a valid access token, refreshing when near expiry."""
    tokens = storage.load(p.cred_file).get("tokens") or {}
    if not tokens.get("access_token"):
        raise AuthError(f"Not signed in to {p.name}. Run the '{p.sign_in_node}' node.")
    expires_at = tokens.get("expires_at")
    if force_refresh or (expires_at and expires_at - REFRESH_MARGIN_S <= time.time()):
        tokens = refresh(session, p)
    return tokens["access_token"]


def status(p: Provider = SUNO) -> dict[str, Any]:
    data = storage.load(p.cred_file)
    tokens = data.get("tokens") or {}
    return {
        "signed_in": bool(tokens.get("access_token")),
        "has_refresh_token": bool(tokens.get("refresh_token")),
        "expires_at": tokens.get("expires_at"),
        "scope": tokens.get("scope"),
        "client_registered": bool((data.get("client") or {}).get("client_id")),
        "credentials_file": str(storage.credentials_path(p.cred_file)),
    }


def sign_out(p: Provider = SUNO) -> None:
    storage.clear_tokens(p.cred_file)


# ---------------------------------------------------------- browser login

def _success_html(p: Provider) -> bytes:
    return (f'<!doctype html><html><body style="font-family:sans-serif;padding:2em">'
            f"<h2>{p.name} is connected to ComfyUI.</h2>"
            "<p>You can close this tab and return to ComfyUI.</p></body></html>").encode()


def _fail_html(p: Provider) -> bytes:
    return (f'<!doctype html><html><body style="font-family:sans-serif;padding:2em">'
            f"<h2>{p.name} sign-in did not complete.</h2>"
            f"<p>Return to ComfyUI and run the {p.sign_in_node} node again.</p></body></html>").encode()


@dataclass
class LoginAttempt:
    auth_url: str
    port: int
    client_id: str
    verifier: str
    state: str
    done: threading.Event = field(default_factory=threading.Event)
    code: str | None = None
    error: str | None = None
    servers: list = field(default_factory=list)
    provider: Provider = SUNO

    def wait(self, timeout: float, session: requests.Session | None = None) -> dict[str, Any]:
        try:
            if not self.done.wait(timeout):
                raise AuthError(f"Timed out after {int(timeout)} s waiting for {self.provider.name} "
                                "sign-in in the browser.")
            if self.error or not self.code:
                raise AuthError(f"{self.provider.name} sign-in failed: {self.error or 'no code returned'}.")
            return exchange_code(self.code, self.verifier, self.client_id, self.port, session,
                                 p=self.provider)
        finally:
            self.close()

    def close(self) -> None:
        servers, self.servers = self.servers, []
        for srv in servers:
            threading.Thread(target=srv.shutdown, daemon=True).start()


class _IPv6Server(HTTPServer):
    address_family = socket.AF_INET6


def _make_handler(attempt: LoginAttempt) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            parsed = urlparse(self.path)
            print(f"[{attempt.provider.name}] Sign-in callback received on {self.server.server_address[0]}: {parsed.path}")
            if parsed.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            qs = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            ok = False
            if qs.get("state") != attempt.state:
                # Not our login (an old tab, or another page): answer, but keep waiting for ours.
                self.send_response(400)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(_fail_html(attempt.provider))
                return
            if "error" in qs:
                attempt.error = qs.get("error_description") or qs["error"]
            elif qs.get("code"):
                attempt.code = qs["code"]
                ok = True
            else:
                attempt.error = "no code in callback"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(_success_html(attempt.provider) if ok else _fail_html(attempt.provider))
            attempt.done.set()

        def log_message(self, *args):  # silence
            pass

    return Handler


def start_login(open_browser: bool = True, session: requests.Session | None = None,
                port: int | None = None,
                opener: Callable[[str], Any] = webbrowser.open, p: Provider = SUNO) -> LoginAttempt:
    port = port or redirect_port()
    meta = auth_server(session, p=p)
    client_id = ensure_client(meta, port, session, p=p)
    verifier, challenge = make_pkce()
    state = secrets.token_urlsafe(24)
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri(port),
        "scope": p.scopes,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": p.mcp_url,
    }
    auth_url = f"{meta['authorization_endpoint']}?{urlencode(params)}"
    attempt = LoginAttempt(auth_url=auth_url, port=port, client_id=client_id, verifier=verifier, state=state,
                           provider=p)
    # Remember the pending login so a pasted callback URL can finish it later.
    storage.update(p.cred_file, pending_login={"client_id": client_id, "verifier": verifier,
                                               "state": state, "port": port,
                                               "created_at": int(time.time())})
    handler = _make_handler(attempt)
    try:
        attempt.servers.append(HTTPServer(("127.0.0.1", port), handler))
    except OSError as exc:
        raise AuthError(
            f"Port {port} is busy, so the sign-in callback can't listen. "
            "Set SUNO_OAUTH_PORT to another port and restart ComfyUI."
        ) from exc
    if redirect_host() == "localhost":
        # Browsers may resolve localhost to ::1 first; listen there too.
        try:
            attempt.servers.append(_IPv6Server(("::1", port), handler))
        except OSError:
            pass
    for srv in attempt.servers:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"[{p.name}] Open this link to sign in: {auth_url}")
    if open_browser:
        try:
            opener(auth_url)
        except Exception:
            pass
    return attempt


def finish_with_pasted(value: str, session: requests.Session | None = None, p: Provider = SUNO) -> dict[str, Any]:
    """Finish a pending login from a pasted callback URL (or bare code)."""
    pending = storage.load(p.cred_file).get("pending_login") or {}
    if not pending.get("verifier"):
        raise AuthError("No sign-in is waiting. Run 'sign in' first, then paste the callback address.")
    value = (value or "").strip()
    code, state = value, None
    if "?" in value or value.startswith("http"):
        qs = {k: v[0] for k, v in parse_qs(urlparse(value).query).items()}
        if "error" in qs:
            raise AuthError(f"{p.name} sign-in failed: {qs.get('error_description') or qs['error']}.")
        code, state = qs.get("code"), qs.get("state")
        if state is not None and state != pending.get("state"):
            raise AuthError("That address belongs to an older sign-in attempt. Run 'sign in' again.")
    if not code:
        raise AuthError("No code found in what was pasted.")
    return exchange_code(code, pending["verifier"], pending["client_id"], pending["port"], session, p=p)
