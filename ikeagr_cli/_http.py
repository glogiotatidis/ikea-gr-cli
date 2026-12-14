"""Dependency-free HTTP transport for www.ikea.gr.

A Response is returned for every HTTP status, including 4xx/5xx. Only a
transport failure (DNS, TLS, timeout, connection reset) raises TransportError.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterable, Optional

BASE_URL = "https://www.ikea.gr"

# Keep this a plain browser string. Some edges reject unknown UA suffixes.
UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class TransportError(RuntimeError):
    """The request never produced an HTTP response."""


class Response:
    __slots__ = ("status", "headers", "text", "url")

    def __init__(
        self, status: int, headers: dict[str, str], text: str, url: str
    ) -> None:
        self.status = status
        self.headers = headers
        self.text = text
        self.url = url

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "")

    @property
    def is_json(self) -> bool:
        return "json" in self.content_type.lower()

    def json(self) -> Any:
        return json.loads(self.text)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<Response {self.status} {self.content_type} {self.url}>"


def _curl_cffi():  # noqa: ANN201
    """Return the curl_cffi requests module, or None when it is not installed."""
    try:
        import curl_cffi.requests as requests  # noqa: PLC0415
    except ImportError:
        return None
    return requests


def _impersonation_enabled() -> bool:
    return os.environ.get("IKEAGR_IMPERSONATE", "").lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


class Session:
    """One cookie jar, one opener, no site logic."""

    def __init__(
        self,
        timeout: float = 30.0,
        cookies: Optional[Iterable[dict[str, Any]]] = None,
        impersonate: Optional[bool] = None,
    ) -> None:
        self.timeout = timeout
        self.jar = http.cookiejar.CookieJar()
        enabled = _impersonation_enabled() if impersonate is None else impersonate
        self._cffi = _curl_cffi() if enabled else None
        # A persistent curl_cffi session keeps cookies across redirect hops
        # (the site bounces the first request back to itself to set one).
        self._cffi_session = self._cffi.Session(impersonate="chrome") if self._cffi else None
        if cookies:
            self.load(cookies)
        self._opener = self._build_opener(follow_redirects=True)

    def _build_opener(self, *, follow_redirects: bool) -> urllib.request.OpenerDirector:
        handlers: list[Any] = [urllib.request.HTTPCookieProcessor(self.jar)]
        if not follow_redirects:
            handlers.append(_NoRedirect())
        return urllib.request.build_opener(*handlers)

    def request(
        self,
        method: str,
        url: str,
        *,
        params: Optional[dict[str, Any]] = None,
        json_body: Any = None,
        form: Optional[dict[str, Any]] = None,
        headers: Optional[dict[str, str]] = None,
        follow_redirects: bool = True,
    ) -> Response:
        if params:
            query = urllib.parse.urlencode(params, doseq=True)
            url = f"{url}{'&' if '?' in url else '?'}{query}"

        data: Optional[bytes] = None
        hdrs = {"User-Agent": UA, "Accept": "application/json, text/plain, */*"}
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode()
            hdrs["Content-Type"] = "application/json"
        elif form is not None:
            data = urllib.parse.urlencode(form, doseq=True).encode()
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        hdrs.update(headers or {})

        if self._cffi is not None:
            return self._impersonated_request(
                method, url, data, hdrs, follow_redirects=follow_redirects
            )

        request = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        opener = (
            self._opener
            if follow_redirects
            else self._build_opener(follow_redirects=False)
        )
        try:
            with opener.open(request, timeout=self.timeout) as raw:
                return Response(
                    raw.status,
                    dict(raw.headers),
                    raw.read().decode("utf-8", "replace"),
                    raw.url,
                )
        except urllib.error.HTTPError as exc:
            return Response(
                exc.code,
                dict(exc.headers or {}),
                exc.read().decode("utf-8", "replace"),
                exc.url or url,
            )
        except (urllib.error.URLError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise TransportError(f"cannot reach {url}: {reason}") from exc

    def _impersonated_request(
        self,
        method: str,
        url: str,
        data: Optional[bytes],
        headers: dict[str, str],
        *,
        follow_redirects: bool,
    ) -> Response:
        """Browser-fingerprinted request; cookies still live in ``self.jar``."""
        try:
            raw = self._cffi_session.request(
                method,
                url,
                data=data,
                headers=headers,
                allow_redirects=follow_redirects,
                timeout=self.timeout,
            )
        except Exception as exc:  # curl_cffi raises its own error classes
            raise TransportError(f"cannot reach {url}: {exc}") from exc

        for cookie in self._cffi_session.cookies.jar:
            self.jar.set_cookie(cookie)
        return Response(
            raw.status_code,
            {k.lower(): v for k, v in raw.headers.items()},
            raw.content.decode("utf-8", "replace"),
            raw.url,
        )

    def get(self, url: str, **kwargs: Any) -> Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> Response:
        return self.request("POST", url, **kwargs)

    def _sync_to_impersonated(self) -> None:
        """Seed the curl_cffi session from the authoritative jar."""
        if self._cffi_session is None:
            return
        for cookie in self.jar:
            self._cffi_session.cookies.jar.set_cookie(cookie)

    def load(self, cookies: Iterable[dict[str, Any]]) -> None:
        host = urllib.parse.urlsplit(BASE_URL).hostname or ""
        for raw in cookies:
            try:
                cookie = http.cookiejar.Cookie(
                    version=0,
                    name=str(raw["name"]),
                    value=str(raw["value"]),
                    port=None,
                    port_specified=False,
                    domain=str(raw.get("domain") or host),
                    domain_specified=False,
                    domain_initial_dot=False,
                    path=str(raw.get("path") or "/"),
                    path_specified=True,
                    secure=bool(raw.get("secure")),
                    expires=raw.get("expires"),
                    discard=False,
                    comment=None,
                    comment_url=None,
                    rest={},
                    rfc2109=False,
                )
                self.jar.set_cookie(cookie)
            except (KeyError, TypeError, ValueError):
                continue
        self._sync_to_impersonated()

    def dump(self) -> list[dict[str, Any]]:
        return [
            {
                "name": cookie.name,
                "value": cookie.value,
                "domain": cookie.domain,
                "path": cookie.path,
                "secure": cookie.secure,
                "expires": cookie.expires,
            }
            for cookie in self.jar
        ]
