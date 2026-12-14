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
    def __init__(self):
        self.jar = http.cookiejar.CookieJar()


class _FakeRaw:
    status_code = 200
    headers = {"Content-Type": "application/json"}
    content = b'{"ok": true}'
    url = "https://www.ikea.gr/x"

    def __init__(self, session):
        self.cookies = session.cookies


class _FakeSession:
    def __init__(self):
        self.cookies = _FakeCookies()
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return _FakeRaw(self)


class _FakeCffi:
    def __init__(self):
        self.sessions = []

    def Session(self, **kwargs):  # noqa: N802 - mirrors the real API
        session = _FakeSession()
        session.init_kwargs = kwargs
        self.sessions.append(session)
        return session


def test_impersonation_uses_persistent_session_and_merges_cookies(monkeypatch):
    fake = _FakeCffi()
    monkeypatch.setattr(_http, "_curl_cffi", lambda: fake)

    session = _http.Session(impersonate=True)
    session.load([{"name": "eStore.SessionID", "value": "abc"}])
    session._cffi_session.cookies.jar.set_cookie(_cookie("CartDirty", "1"))

    response = session.get("https://www.ikea.gr/x")

    assert response.status == 200
    assert response.text == '{"ok": true}'
    method, url, kwargs = session._cffi_session.calls[0]
    assert (method, url) == ("GET", "https://www.ikea.gr/x")
    assert kwargs["allow_redirects"] is True
    assert {cookie.name for cookie in session.jar} == {"eStore.SessionID", "CartDirty"}
    # Cookies imported before the first request reach the cffi jar.
    assert "eStore.SessionID" in {
        cookie.name for cookie in session._cffi_session.cookies.jar
    }


def test_cookies_can_be_loaded_at_construction(monkeypatch):
    fake = _FakeCffi()
    monkeypatch.setattr(_http, "_curl_cffi", lambda: fake)

    session = _http.Session(
        cookies=[{"name": "eStore.SessionID", "value": "abc"}], impersonate=True
    )

    assert {cookie.name for cookie in session.jar} == {"eStore.SessionID"}
    assert {
        cookie.name for cookie in session._cffi_session.cookies.jar
    } == {"eStore.SessionID"}


def test_impersonation_off_never_imports_curl_cffi(monkeypatch):
    monkeypatch.setenv("IKEAGR_IMPERSONATE", "0")
    monkeypatch.setattr(
        _http, "_curl_cffi", lambda: (_ for _ in ()).throw(AssertionError("imported"))
    )
    assert _http.Session()._cffi is None
