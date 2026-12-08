"""Small REST client for the MozartAI developer API (https://api.mozartai.com/v1).

Auth: ``Authorization: Bearer <API key>``. The key comes from the
``MOZART_API_KEY`` environment variable, or from ``mozart.json`` in the
extension's config folder (``<ComfyUI>/user/suno/``), which the
"Mozart API Key" node writes. It is never stored in a workflow.

Credit safety: every write sends an ``idempotency-key`` header. The key is
derived from the request itself plus the node's ``run_number``, so retries,
re-runs and ComfyUI restarts return the first job instead of charging again.
Rate-limited (429) and temporary (5xx) failures are retried with the same key.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Any

import requests

from . import storage

BASE_URL = os.environ.get("MOZART_API_BASE", "https://api.mozartai.com/v1").rstrip("/")
KEY_FILE = "mozart.json"
MAX_RETRIES = 3
MAX_RETRY_WAIT = 60.0


class MozartError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


# ------------------------------------------------------------------ API key

def _key_path():
    return storage.config_dir() / KEY_FILE


def saved_key() -> str:
    path = _key_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(data.get("api_key") or "").strip() if isinstance(data, dict) else ""


def api_key() -> str:
    return os.environ.get("MOZART_API_KEY", "").strip() or saved_key()


def key_source() -> str:
    if os.environ.get("MOZART_API_KEY", "").strip():
        return "MOZART_API_KEY environment variable"
    if saved_key():
        return str(_key_path())
    return ""


def save_key(key: str) -> None:
    path = _key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"api_key": key.strip()}, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def remove_key() -> bool:
    try:
        _key_path().unlink()
        return True
    except OSError:
        return False


def mask(key: str) -> str:
    return (key[:6] + "..." + key[-4:]) if len(key) > 12 else "***"


# --------------------------------------------------------------- idempotency

def idempotency_key(operation: str, payload: dict[str, Any], run_number: int) -> str:
    """Stable key (<= 255 chars) for one intended action: same request + same run = same key."""
    blob = json.dumps({"op": operation, "p": payload, "run": int(run_number)},
                      sort_keys=True, ensure_ascii=False)
    return "comfyui-mozart-" + hashlib.sha256(blob.encode()).hexdigest()[:40]


# -------------------------------------------------------------------- client

def _error_from(res) -> MozartError:
    try:
        body = res.json()
    except Exception:
        body = None
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        code = err.get("code") or err.get("type") or ""
        msg = err.get("message") or "request failed"
        rid = err.get("request_id")
        text = f"Mozart API error {res.status_code} {code}: {msg}" + (f" (request {rid})" if rid else "")
    else:
        code = ""
        text = f"Mozart API error {res.status_code}: {(getattr(res, 'text', '') or '')[:300]}"
    hint = {
        401: "Check the API key (Mozart API Key node, or MOZART_API_KEY).",
        402: "Not enough Mozart credits, or your plan doesn't include this.",
        403: "The API key lacks the scope for this call.",
    }.get(res.status_code)
    if hint:
        text += f"\n{hint}"
    return MozartError(text, res.status_code, code or None)


def _retry_after(res, attempt: int) -> float:
    wait = None
    try:
        wait = float((res.headers or {}).get("Retry-After"))
    except (TypeError, ValueError):
        pass
    if wait is None:
        try:
            wait = float(res.json()["error"]["details"]["retry_after_seconds"])
        except Exception:
            wait = None
    if wait is None:
        wait = 2.0 * (2 ** attempt)
    return max(0.5, min(wait, MAX_RETRY_WAIT))


class MozartClient:
    def __init__(self, key: str | None = None, http=None, base_url: str = BASE_URL, sleep=time.sleep):
        self.key = (key if key is not None else api_key()).strip()
        self.http = http or requests.Session()
        self.base_url = base_url.rstrip("/")
        self.sleep = sleep

    def _headers(self, idem: str | None) -> dict[str, str]:
        if not self.key:
            raise MozartError("No Mozart API key. Save one with the 'Mozart API Key' node, "
                              "or set the MOZART_API_KEY environment variable, then run again.")
        h = {"Authorization": f"Bearer {self.key}", "Accept": "application/json",
             "User-Agent": "comfyui-mozart-extension"}
        if idem:
            h["idempotency-key"] = idem
        return h

    def request(self, method: str, path: str, body: dict[str, Any] | None = None,
                idem: str | None = None, params: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = self._headers(idem)
        for attempt in range(MAX_RETRIES + 1):
            try:
                if method == "GET":
                    res = self.http.get(url, headers=headers, params=params, timeout=(10, 60))
                else:
                    res = self.http.post(url, headers=headers, json=body or {}, timeout=(10, 60))
            except requests.RequestException as exc:
                # A write is only safe to resend when it carries an idempotency key.
                if attempt < MAX_RETRIES and (method == "GET" or idem):
                    self.sleep(2.0 * (2 ** attempt))
                    continue
                raise MozartError(f"Could not reach Mozart ({type(exc).__name__}).") from None
            status = res.status_code
            if status in (200, 201, 202):
                try:
                    return res.json()
                except ValueError:
                    raise MozartError(f"Mozart sent a reply that isn't JSON (HTTP {status}).") from None
            retryable = status == 429 or status >= 500
            if retryable and attempt < MAX_RETRIES and (method == "GET" or idem):
                wait = _retry_after(res, attempt)
                print(f"[Mozart] {method} {path}: HTTP {status}, retrying in {wait:.0f} s (same idempotency key)")
                self.sleep(wait)
                continue
            raise _error_from(res)
        raise MozartError("Mozart request failed after retries.")  # pragma: no cover

    def get(self, path: str, **params) -> dict[str, Any]:
        return self.request("GET", path, params=params or None)

    def post(self, path: str, body: dict[str, Any] | None = None, idem: str | None = None) -> dict[str, Any]:
        return self.request("POST", path, body, idem)

    # ---- convenience

    def wait_jobs(self, job_ids: list[str], until: str = "complete", max_wait_s: int = 600,
                  clock=time.monotonic) -> list[dict[str, Any]]:
        """Call /jobs/wait (each call holds up to 25 s) until every job has settled."""
        deadline = clock() + max_wait_s
        while True:
            left = max(0, int(deadline - clock()))
            res = self.post("jobs/wait", {"job_ids": job_ids[:20], "until": until,
                                          "wait_seconds": min(25, left)})
            jobs = [j for j in res.get("jobs") or [] if isinstance(j, dict)]
            if res.get("all_settled") or (jobs and all(j.get("status") in SETTLED for j in jobs)):
                return jobs
            if clock() >= deadline:
                states = ", ".join(f"{j.get('id', '?')}={j.get('status', '?')}" for j in jobs)
                raise MozartError(f"Mozart jobs not finished after {max_wait_s} s ({states}). "
                                  "Run the node again to keep waiting; nothing is charged twice.")
            pause = res.get("poll_after_seconds")
            if pause:
                self.sleep(min(float(pause), 10.0))

    def wait_song(self, song_id: str, max_wait_s: int = 600, clock=time.monotonic) -> dict[str, Any]:
        deadline = clock() + max_wait_s
        while True:
            song = self.get(f"songs/{song_id}")
            status = str(song.get("status", "")).lower()
            if status == "ready":
                return song
            if status == "failed":
                raise MozartError(f"Mozart reports song {song_id} failed.")
            if clock() >= deadline:
                raise MozartError(f"Song {song_id} still {status or 'generating'} after {max_wait_s} s. "
                                  "Run again to keep waiting.")
            self.sleep(5)


SETTLED = ("succeeded", "failed", "cancelled")
