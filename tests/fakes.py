"""Tiny stand-in for requests/Session used by the tests."""

import json as _json


class FakeResponse:
    def __init__(self, status=200, body=None, headers=None, text=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {"Content-Type": "application/json"}
        self.text = text if text is not None else _json.dumps(body)

    def json(self):
        if self._body is None:
            return _json.loads(self.text)
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeHTTP:
    def __init__(self):
        self.gets, self.posts = [], []
        self._get, self._post = {}, {}

    def on_get(self, url, resp):
        self._get[url] = resp

    def on_post(self, url, resp):
        self._post[url] = resp

    def get(self, url, **kw):
        self.gets.append((url, kw))
        return self._get.get(url, FakeResponse(404, {}))

    def post(self, url, **kw):
        self.posts.append((url, kw))
        r = self._post.get(url, FakeResponse(404, {}))
        return r(url, kw) if callable(r) else r
