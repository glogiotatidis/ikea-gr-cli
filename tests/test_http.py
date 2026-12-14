"""Transport routing: stdlib by default, curl_cffi when impersonation is on."""

from __future__ import annotations

import http.cookiejar

from ikeagr_cli import _http


def _cookie(name: str, value: str) -> http.cookiejar.Cookie:
    return http.cookiejar.Cookie(
        version=0,
        name=name,
        value=value,
        port=None,
        port_specified=False,
        domain="www.ikea.gr",
        domain_specified=False,
        domain_initial_dot=False,
        path="/",
        path_specified=True,
        secure=False,
        expires=None,
        discard=False,
        comment=None,
        comment_url=None,
        rest={},
        rfc2109=False,
    )


class _FakeCookies:
    def __init__(self, cookies):
        self.jar = cookies


class _FakeRaw:
    status_code = 200
    headers = {"Content-Type": "application/json"}
    content = b'{"ok": true}'
    url = "https://www.ikea.gr/x"

    def __init__(self, cookies):
        self.cookies = _FakeCookies(cookies)


class _FakeCffi:
    def __init__(self, cookies):
        self.calls = []
        self._cookies = cookies

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return _FakeRaw(self._cookies)


def test_impersonation_forwards_cookies_and_merges_response(monkeypatch):
    server_cookie = _cookie("CartDirty", "1")
    fake = _FakeCffi([server_cookie])
    monkeypatch.setattr(_http, "_curl_cffi", lambda: fake)

    session = _http.Session(impersonate=True)
    session.load([{"name": "eStore.SessionID", "value": "abc"}])

    response = session.get("https://www.ikea.gr/x")

    assert response.status == 200
    assert response.text == '{"ok": true}'
    method, url, kwargs = fake.calls[0]
    assert (method, url) == ("GET", "https://www.ikea.gr/x")
    assert kwargs["cookies"] == {"eStore.SessionID": "abc"}
    assert kwargs["impersonate"] == "chrome"
    assert {cookie.name for cookie in session.jar} == {"eStore.SessionID", "CartDirty"}


def test_impersonation_off_never_imports_curl_cffi(monkeypatch):
    monkeypatch.setenv("IKEAGR_IMPERSONATE", "0")
    monkeypatch.setattr(
        _http, "_curl_cffi", lambda: (_ for _ in ()).throw(AssertionError("imported"))
    )
    assert _http.Session()._cffi is None
