"""The www.ikea.gr API in one place.

If the site changes an endpoint or a form field, this file is the only one to touch.
Markup/JSON shape changes belong in parse.py.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Optional
from urllib.parse import quote, urljoin

from . import __version__, _http, parse, store

BASE_URL = os.environ.get("IKEAGR_BASE_URL", "https://www.ikea.gr").rstrip("/")

SEARCH_PATH = {"el": "/apotelesmata-anazitisis/", "en": "/en/search-results/"}
STORES_PATH = {"el": "/katastimata/", "en": "/en/stores/"}
CART_PATH = {"el": "/kalathi-agoron/", "en": "/en/cart/"}
PRODUCT_PATH = {"el": "/proioda/{sku}/", "en": "/en/products/{sku}/"}

CART_ADD_PATH = "/ajax/Atcom.Sites.Ikea.Components.Cart.Add/"
AVAILABILITY_PATH = "/ajax/Atcom.Sites.Ikea.Components.ProductDetail.StoresAvailability/"
USER_CONTEXT_PATH = "/ajax/Atcom.Sites.Ikea.Components.ClientContext.Index/?type=User"
LOGIN_PATH = "/account/login/?$component=Atcom.Sites.Ikea.Components.Account.Account.Login"

PAGE_SIZE = 24


class SiteError(RuntimeError):
    """A coded failure with a process exit status."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "api_error",
        exit_code: int = 1,
        details: Any = None,
        status: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.exit_code = exit_code
        self.details = details
        self.status = status

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": str(self)}
        if self.details is not None:
            payload["details"] = self.details
        if self.status is not None:
            payload["status"] = self.status
        return payload


class AuthRequired(SiteError):
    def __init__(self, message: str = "login required") -> None:
        super().__init__(message, code="auth_required", exit_code=3)


def _lang(value: Optional[str]) -> str:
    lang = (value or os.environ.get("IKEAGR_LANG") or "el").lower()
    return lang if lang in SEARCH_PATH else "el"


def _check(response: _http.Response, what: str) -> None:
    if response.status == 401:
        raise AuthRequired(f"{what} requires login (HTTP {response.status})")
    if response.status >= 400:
        raise SiteError(
            f"{what} returned HTTP {response.status}",
            code="upstream_status",
            exit_code=4,
            status=response.status,
        )


class Client:
    def __init__(
        self,
        *,
        timeout: float = 30.0,
        retries: int = 2,
        verbose: bool = False,
        lang: Optional[str] = None,
    ) -> None:
        self.timeout = timeout
        self.retries = retries
        self.verbose = verbose
        self.lang = _lang(lang)
        self.session = _http.Session(timeout=timeout, cookies=store.load_cookies())

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        """Persist the cookie jar (guest cart session lives there)."""
        try:
            store.save_cookies(self.session.dump())
        except store.StoreError:
            pass

    def _log(self, message: str) -> None:
        if self.verbose:
            import sys

            print(message, file=sys.stderr)

    def info(self) -> dict[str, Any]:
        return {
            "base_url": BASE_URL,
            "config_dir": str(store.config_dir()),
            "cookie_file": str(store.cookie_path()),
            "has_saved_cookies": bool(self.session.dump()),
            "version": __version__,
            "user_agent": _http.UA,
        }

    def _request(
        self,
        method: str,
        path: str,
        *,
        retries: Optional[int] = None,
        **kwargs: Any,
    ) -> _http.Response:
        url = path if path.startswith(("http://", "https://")) else BASE_URL + path
        attempts = self.retries if retries is None else retries
        last_error: Optional[BaseException] = None
        for attempt in range(attempts + 1):
            self._log(f"{method} {url}")
            try:
                response = self.session.request(method, url, **kwargs)
            except _http.TransportError as exc:
                last_error = exc
            else:
                self._log(f"  -> {response.status}")
                if response.status < 500:
                    return response
                last_error = SiteError(
                    f"{path} returned HTTP {response.status}",
                    code="upstream_status",
                    exit_code=4,
                    status=response.status,
                )
            if attempt < attempts:
                time.sleep(0.6 * (attempt + 1))
        raise SiteError(
            str(last_error) or f"cannot reach {BASE_URL}",
            code="network_error",
            exit_code=4,
        )

    # -- search / product -------------------------------------------------

    def _search_page(
        self, term: str, lang: str, page: int, color: Optional[str] = None
    ) -> _http.Response:
        if page == 1:
            path = SEARCH_PATH[lang]
            params: dict[str, Any] = {"query": term}
            if lang == "el":
                params["searchtype"] = "Products"
            if color:
                params["Color"] = color
        else:
            path = (
                f"{SEARCH_PATH[lang]}?$component=Atcom.Sites.Ikea.Components.Search.Index"
                f"&query={quote(term)}&searchtype=Products&pg={page}&endlessajax=true"
            )
            params = {"Color": color} if color else {}
        return self._request("GET", path, params=params or None)

    def search(
        self,
        term: str,
        *,
        limit: Optional[int] = None,
        lang: Optional[str] = None,
        color: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        lang = _lang(lang or self.lang)
        wanted = limit or PAGE_SIZE
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        page = 1
        while len(results) < wanted and page <= 20:
            response = self._search_page(term, lang, page, color)
            _check(response, "search")

            # An exact article-number query redirects to the product page.
            product = parse.parse_product(response.text)
            if product is not None and parse.normalize_sku(response.url):
                if product["id"] not in seen:
                    results.append(
                        {
                            "id": product["id"],
                            "article_number": product["article_number"],
                            "name": product["name"],
                            "brand": product["brand"],
                            "price": product["price"],
                            "original_price": product["original_price"],
                            "currency": product["currency"],
                            "category": product["category"],
                            "url": product["url"],
                            "image": product["image"],
                            "available": product["in_stock"],
                        }
                    )
                break

            fresh = 0
            for row in parse.parse_search_tiles(response.text):
                if row["id"] not in seen:
                    seen.add(row["id"])
                    results.append(row)
                    fresh += 1
            if fresh == 0:
                break
            page += 1
        return results[:wanted]

    def _product_from_url(self, url: str) -> Optional[dict[str, Any]]:
        response = self._request("GET", url)
        if response.status >= 400:
            return None
        return parse.parse_product(response.text)

    def show(self, product: str, *, lang: Optional[str] = None) -> dict[str, Any]:
        lang = _lang(lang or self.lang)
        text = str(product).strip()
        found: Optional[dict[str, Any]] = None

        if text.startswith(("http://", "https://")):
            found = self._product_from_url(text)
        else:
            sku = parse.normalize_sku(text)
            if sku:
                if lang == "el":
                    found = self._product_from_url(PRODUCT_PATH["el"].format(sku=sku))
                    if found is not None and found["id"] != sku:
                        found = None
                if found is None:
                    # English bare-id URLs land on a listing page and English
                    # article search returns no tiles; resolve the Greek page
                    # first, then find this variant's English URL by brand.
                    for row in self.search(sku, limit=PAGE_SIZE, lang=lang):
                        if row["id"] == sku and row.get("url"):
                            found = self._product_from_url(row["url"])
                            break
                    if found is None:
                        greek = self._product_from_url(
                            PRODUCT_PATH["el"].format(sku=sku)
                        )
                        if greek is not None and greek["id"] == sku:
                            brand = greek.get("brand")
                            if brand and lang == "en":
                                for row in self.search(brand, limit=96, lang="en"):
                                    if row["id"] == sku and row.get("url"):
                                        found = self._product_from_url(row["url"])
                                        break
                            if found is None:
                                found = greek

        if found is None:
            raise SiteError(
                f"product not found: {product}", code="product_not_found", exit_code=1
            )
        return found

    def availability(
        self, product: str, *, lang: Optional[str] = None
    ) -> dict[str, Any]:
        sku = parse.normalize_sku(product)
        if sku is None and not str(product).startswith(("http://", "https://")):
            raise SiteError(
                f"invalid product: {product}", code="invalid_product", exit_code=2
            )
        if sku is None:  # a product URL
            shown = self.show(product, lang=lang)
            sku = shown["id"]
        response = self._request(
            "GET", AVAILABILITY_PATH, params={"sku": sku},
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        _check(response, "availability")
        rows = parse.parse_availability(response.text)
        if not rows:
            raise SiteError(
                f"no availability returned for {sku}", code="product_not_found", exit_code=1
            )
        return {
            "id": sku,
            "article_number": parse.article_number(sku),
            "count": len(rows),
            "stores": rows,
        }

    def stores(self, *, lang: Optional[str] = None) -> list[dict[str, Any]]:
        lang = _lang(lang or self.lang)
        response = self._request("GET", STORES_PATH[lang])
        _check(response, "stores")
        return parse.parse_stores(response.text)

    # -- auth -------------------------------------------------------------

    def login(
        self,
        email: str,
        password: str,
        *,
        account_type: str = "Individual",
        remember: bool = False,
    ) -> dict[str, Any]:
        """Log in with the site's own form endpoint (invisible reCAPTCHA is disabled).

        The password is only sent in this request; it is never stored or logged.
        Success is decided by the protected user endpoint, not by the response body.
        """
        response = self._request(
            "POST",
            LOGIN_PATH,
            form={
                "AccountType": account_type,
                "Email": email,
                "Password": password,
                "RememberMe": "true" if remember else "false",
            },
            retries=0,
            headers={
                "X-Requested-With": "XMLHttpRequest",
                "Referer": f"{BASE_URL}/account/login/",
            },
        )
        if response.status >= 400:
            raise SiteError(
                f"login returned HTTP {response.status}",
                code="upstream_status",
                exit_code=4,
                status=response.status,
            )
        try:
            status = self.auth_status()
        except AuthRequired:
            status = {"logged_in": False}
        if not status["logged_in"]:
            raise SiteError(
                "login failed: the site did not accept these credentials",
                code="login_failed",
                exit_code=3,
            )
        return status

    def auth_status(self) -> dict[str, Any]:
        """POST (GET is soft-404); returns the site's own user-context flags."""
        response = self._request(
            "POST", USER_CONTEXT_PATH,
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        _check(response, "auth status")
        try:
            payload = response.json()
        except ValueError as exc:
            raise SiteError("auth status returned a non-JSON response", code="parse_error") from exc
        if not isinstance(payload, dict) or "LoggedIn" not in payload:
            raise SiteError("auth status returned an unexpected response", code="parse_error")
        return {
            "logged_in": bool(payload.get("LoggedIn")),
            "name": parse.clean(payload.get("Name")),
            "is_ikea_family": bool(payload.get("IsIkeaFamily")),
            "points_balance": payload.get("PointBalance"),
            "is_business": bool(payload.get("IsBusiness")),
            "company_name": parse.clean(payload.get("CompanyName")),
        }

    def import_cookies(self, cookies: list[dict[str, Any]]) -> dict[str, Any]:
        """Validate imported cookies against the user endpoint before replacing the jar."""
        previous = self.session.dump()
        self.session.load(cookies)
        try:
            status = self.auth_status()
        except SiteError:
            self.session.jar.clear()
            self.session.load(previous)
            raise
        if not status["logged_in"]:
            self.session.jar.clear()
            self.session.load(previous)
            raise AuthRequired("imported cookies do not belong to a logged-in session")
        store.save_cookies(self.session.dump())
        return status

    def logout(self) -> None:
        """Clear local cookies even if the network is unreachable."""
        self.session.jar.clear()
        store.save_cookies([])

    # -- guest cart --------------------------------------------------------

    def _cart_state(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """(public cart document, internal state with raw rows/urls)."""
        response = self._request("GET", CART_PATH[self.lang])
        _check(response, "cart")
        parsed = parse.parse_cart_page(response.text)
        public = {
            "count": parsed["count"],
            "item_count": parsed["item_count"],
            "items": parsed["items"],
            "subtotal_ex_vat": parsed["subtotal_ex_vat"],
            "vat_amount": parsed["vat_amount"],
            "total_inc_vat": parsed["total_inc_vat"],
            "currency": parsed["currency"],
            "shipping_calculated": parsed["shipping_calculated"],
        }
        return public, parsed

    def cart(self) -> dict[str, Any]:
        public, _ = self._cart_state()
        return public

    def _raw_item(self, parsed: dict[str, Any], sku: str) -> Optional[dict[str, Any]]:
        for row in parsed["raw_items"]:
            if parse.clean(row.get("SKU")) == sku:
                return row
        return None

    def _post_cart_json(self, url: str, body: Any) -> dict[str, Any]:
        response = self._request(
            "POST",
            url,
            json_body=body if body is not None else {},
            retries=0,  # a timeout here is ambiguous; never blind-retry a mutation
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        _check(response, "cart update")
        try:
            payload = response.json()
        except ValueError as exc:
            raise SiteError("cart update returned a non-JSON response", code="parse_error") from exc
        if not isinstance(payload, dict):
            raise SiteError("cart update returned an unexpected response", code="parse_error")
        return payload

    def cart_add(
        self, sku_value: Any, *, quantity: int = 1, lang: Optional[str] = None
    ) -> dict[str, Any]:
        sku = parse.normalize_sku(sku_value)
        if sku is None:
            raise SiteError(f"invalid product: {sku_value}", code="invalid_product", exit_code=2)
        previous, _ = self._cart_state()
        previous_qty = next(
            (item["quantity"] or 0 for item in previous["items"] if item["id"] == sku), 0
        )
        response = self._request(
            "POST",
            CART_ADD_PATH,
            form={"sku": sku, "quantity": quantity},
            retries=0,  # additive: a blind retry would double the quantity
            headers={"X-Requested-With": "XMLHttpRequest"},
        )
        _check(response, "cart add")
        try:
            payload = response.json()
        except ValueError as exc:
            raise SiteError("cart add returned a non-JSON response", code="parse_error") from exc
        if not isinstance(payload, dict) or not payload.get("Success"):
            raise SiteError(
                "cart add failed",
                code="cart_add_failed",
                details={"sku": sku, "response": payload if isinstance(payload, dict) else None},
            )
        cart, _ = self._cart_state()  # read-after-write: summary quantities are stale
        resulting = next(
            (item["quantity"] or 0 for item in cart["items"] if item["id"] == sku), None
        )
        if resulting is None:
            resulting = previous_qty + quantity
        return {
            "sku": sku,
            "requested_quantity": quantity,
            "resulting_quantity": resulting,
            "cart": cart,
        }

    def cart_set(
        self, sku_value: Any, quantity: int, *, lang: Optional[str] = None
    ) -> dict[str, Any]:
        sku = parse.normalize_sku(sku_value)
        if sku is None:
            raise SiteError(f"invalid product: {sku_value}", code="invalid_product", exit_code=2)
        _, parsed = self._cart_state()
        raw = self._raw_item(parsed, sku)
        if raw is None:
            raise SiteError(
                f"cart item not found: {sku}", code="cart_item_not_found", exit_code=1
            )
        previous_qty = int(raw.get("OriginalQuantity") or 0)
        if quantity == 0:
            result = self._remove_with(raw, parsed)
            return {
                "sku": sku,
                "previous_quantity": previous_qty,
                "requested_quantity": 0,
                "resulting_quantity": 0,
                "removed": True,
                "cart": result,
            }
        update_url = parsed["urls"].get("UpdateUrl")
        if not update_url:
            raise SiteError("cart update URL not found on cart page", code="parse_error")
        body = dict(raw)
        body["Quantity"] = quantity
        body["AnalyticsIndex"] = (raw.get("AnalyticsData") or {}).get("Index")
        body["AnalyticsTitle"] = (raw.get("AnalyticsData") or {}).get("ListName")
        payload = self._post_cart_json(update_url, body)
        if not payload.get("Success"):
            raise SiteError("cart set failed", code="cart_add_failed", details={"sku": sku})
        cart, _ = self._cart_state()
        resulting = next(
            (item["quantity"] or 0 for item in cart["items"] if item["id"] == sku), 0
        )
        return {
            "sku": sku,
            "previous_quantity": previous_qty,
            "requested_quantity": quantity,
            "resulting_quantity": resulting,
            "removed": resulting == 0,
            "cart": cart,
        }

    def _remove_with(self, raw: dict[str, Any], parsed: dict[str, Any]) -> dict[str, Any]:
        remove_url = parsed["urls"].get("RemoveUrl")
        if not remove_url:
            raise SiteError("cart remove URL not found on cart page", code="parse_error")
        body = dict(raw)
        body["Quantity"] = 0
        payload = self._post_cart_json(remove_url, body)
        if payload.get("Success") is False:
            raise SiteError("cart remove failed", code="cart_add_failed")
        cart, _ = self._cart_state()
        return cart

    def cart_remove(self, sku_value: Any, *, lang: Optional[str] = None) -> dict[str, Any]:
        sku = parse.normalize_sku(sku_value)
        if sku is None:
            raise SiteError(f"invalid product: {sku_value}", code="invalid_product", exit_code=2)
        _, parsed = self._cart_state()
        raw = self._raw_item(parsed, sku)
        if raw is None:
            raise SiteError(
                f"cart item not found: {sku}", code="cart_item_not_found", exit_code=1
            )
        cart = self._remove_with(raw, parsed)
        removed = all(item["id"] != sku for item in cart["items"])
        return {"sku": sku, "removed": removed, "cart": cart}

    def cart_clear(self, *, lang: Optional[str] = None) -> dict[str, Any]:
        _, parsed = self._cart_state()
        removed_count = parsed["count"]
        clear_url = parsed["urls"].get("ClearUrl")
        cart = None
        if clear_url:
            try:
                self._post_cart_json(clear_url, {})
                cart, _ = self._cart_state()
                if cart["count"] != 0:
                    cart = None
            except SiteError:
                cart = None
        if cart is None:  # fall back to removing each line with the proven endpoint
            for raw in list(parsed["raw_items"]):
                self._remove_with(raw, parsed)
            cart, _ = self._cart_state()
        return {"removed_count": removed_count, "cart": cart}
