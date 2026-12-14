"""Command line interface: `ikeagr search`, `ikeagr cart`, ...

No prompts. Everything an assistant needs is a flag or an environment variable.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from typing import Any, Optional, Sequence

from . import __version__
from .api import AuthRequired, Client, SiteError
from .parse import normalize_sku

EXIT_OK = 0
EXIT_RUNTIME = 1
EXIT_USAGE = 2
EXIT_AUTH = 3
EXIT_NETWORK = 4
EXIT_INTERRUPTED = 130


class UsageError(Exception):
    def __init__(self, message: str, code: str = "usage") -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class _Parser(argparse.ArgumentParser):
    """argparse that reports usage errors through the normal error channel."""

    def error(self, message: str) -> None:
        raise UsageError(message)


def json_mode(args: Optional[argparse.Namespace], force: bool = False) -> bool:
    return force or bool(getattr(args, "json", False)) or not sys.stdout.isatty()


def _emit(document: dict[str, Any], args: argparse.Namespace) -> int:
    if json_mode(args):
        json.dump(document, sys.stdout, ensure_ascii=False, indent=2)
        print()
    else:
        print(_render(document))
    return EXIT_OK


def _fail(
    exc: BaseException,
    args: Optional[argparse.Namespace],
    *,
    code: str,
    exit_code: int,
    details: Any = None,
    force_json: bool = False,
) -> int:
    if json_mode(args, force_json):
        error: dict[str, Any] = {"code": code, "message": str(exc)}
        if details is not None:
            error["details"] = details
        json.dump(
            {"ok": False, "error": error},
            sys.stdout,
            ensure_ascii=False,
            indent=2,
        )
        print()
    else:
        print(f"error [{code}]: {exc}", file=sys.stderr)
    return exit_code


def build_client(args: argparse.Namespace) -> Client:
    return Client(
        timeout=getattr(args, "timeout", 30.0),
        verbose=getattr(args, "verbose", False),
        lang=getattr(args, "lang", None),
    )


def _sku_or_usage(value: str) -> str:
    if value.strip().startswith(("http://", "https://")):
        return value.strip()
    sku = normalize_sku(value)
    if sku is None:
        raise UsageError(
            f"invalid product {value!r}: use an article number or a product URL",
            code="invalid_product",
        )
    return sku


def cmd_search(args: argparse.Namespace) -> int:
    query = args.query.strip()
    if not query:
        raise UsageError("search query must not be blank", code="invalid_query")
    if args.limit < 1:
        raise UsageError("--limit must be at least 1", code="invalid_query")

    client = build_client(args)
    try:
        results = client.search(query, limit=args.limit, color=args.color)
    finally:
        client.close()

    return _emit(
        {
            "ok": True,
            "command": "search",
            "query": query,
            "lang": getattr(args, "lang", None) or "el",
            "color": args.color,
            "count": len(results),
            "results": results,
        },
        args,
    )


def cmd_show(args: argparse.Namespace) -> int:
    target = _sku_or_usage(args.product)
    client = build_client(args)
    try:
        product = client.show(target)
    finally:
        client.close()
    return _emit({"ok": True, "command": "show", "product": product}, args)


def cmd_availability(args: argparse.Namespace) -> int:
    target = _sku_or_usage(args.product)
    client = build_client(args)
    try:
        document = client.availability(target)
    finally:
        client.close()
    document.update({"ok": True, "command": "availability"})
    return _emit(document, args)


def cmd_stores(args: argparse.Namespace) -> int:
    client = build_client(args)
    try:
        stores = client.stores()
    finally:
        client.close()
    return _emit(
        {"ok": True, "command": "stores", "lang": getattr(args, "lang", None) or "el", "count": len(stores), "stores": stores},
        args,
    )


def cmd_cart(args: argparse.Namespace) -> int:
    client = build_client(args)
    try:
        cart = client.cart()
    finally:
        client.close()
    document = {"ok": True, "command": "cart"}
    document.update(cart)
    return _emit(document, args)


def cmd_cart_add(args: argparse.Namespace) -> int:
    sku = _sku_or_usage(args.sku)
    if sku.startswith(("http://", "https://")):
        sku = normalize_sku(sku) or sku
    if args.qty < 1:
        raise UsageError("--qty must be at least 1", code="invalid_quantity")
    client = build_client(args)
    try:
        result = client.cart_add(sku, quantity=args.qty)
    finally:
        client.close()
    document = {"ok": True, "command": "cart_add"}
    document.update(result)
    return _emit(document, args)


def cmd_cart_set(args: argparse.Namespace) -> int:
    sku = _sku_or_usage(args.sku)
    if args.quantity < 0:
        raise UsageError("quantity must be at least 0", code="invalid_quantity")
    client = build_client(args)
    try:
        result = client.cart_set(sku, args.quantity)
    finally:
        client.close()
    document = {"ok": True, "command": "cart_set"}
    document.update(result)
    return _emit(document, args)


def cmd_cart_remove(args: argparse.Namespace) -> int:
    sku = _sku_or_usage(args.sku)
    client = build_client(args)
    try:
        result = client.cart_remove(sku)
    finally:
        client.close()
    document = {"ok": True, "command": "cart_remove"}
    document.update(result)
    return _emit(document, args)


def cmd_cart_clear(args: argparse.Namespace) -> int:
    client = build_client(args)
    try:
        result = client.cart_clear()
    finally:
        client.close()
    document = {"ok": True, "command": "cart_clear"}
    document.update(result)
    return _emit(document, args)


def _parse_cookie(value: str) -> dict[str, Any]:
    if "=" not in value:
        raise UsageError(f"invalid --cookie {value!r}: expected NAME=VALUE", code="invalid_cookie")
    name, _, cookie_value = value.partition("=")
    name = name.strip()
    if not name:
        raise UsageError(f"invalid --cookie {value!r}: empty cookie name", code="invalid_cookie")
    return {"name": name, "value": cookie_value.strip(), "domain": ".ikea.gr", "path": "/"}


def _read_password(args: argparse.Namespace) -> str:
    """Password from stdin or the environment. Never argv, never a prompt, never a log."""
    if args.password_stdin:
        password = sys.stdin.read().rstrip("\r\n")
    else:
        password = os.environ.get("IKEAGR_PASSWORD", "")
    if not password:
        raise UsageError(
            "password required: pipe it with --password-stdin or set IKEAGR_PASSWORD",
            code="password_required",
        )
    return password


def cmd_auth_login(args: argparse.Namespace) -> int:
    email = (args.email or os.environ.get("IKEAGR_EMAIL") or "").strip()
    if not email:
        raise UsageError("email required: pass --email or set IKEAGR_EMAIL", code="invalid_email")
    password = _read_password(args)
    client = build_client(args)
    try:
        status = client.login(
            email, password, account_type=args.account_type, remember=args.remember
        )
    finally:
        client.close()
    document = {"ok": True, "command": "auth_login"}
    document.update(status)
    return _emit(document, args)


def cmd_auth_status(args: argparse.Namespace) -> int:
    client = build_client(args)
    try:
        status = client.auth_status()
    finally:
        client.close()
    document = {"ok": True, "command": "auth_status"}
    document.update(status)
    return _emit(document, args)


def cmd_auth_import(args: argparse.Namespace) -> int:
    cookies = [_parse_cookie(value) for value in args.cookie]
    if not cookies:
        raise UsageError("at least one --cookie NAME=VALUE is required", code="invalid_cookie")
    client = build_client(args)
    try:
        status = client.import_cookies(cookies)
    finally:
        client.close()
    document = {"ok": True, "command": "auth_import"}
    document.update(status)
    return _emit(document, args)


def cmd_auth_logout(args: argparse.Namespace) -> int:
    client = build_client(args)
    try:
        client.logout()
    finally:
        client.close()
    return _emit({"ok": True, "command": "auth_logout", "logged_in": False}, args)


def cmd_info(args: argparse.Namespace) -> int:
    client = build_client(args)
    try:
        document = client.info()
    finally:
        pass  # info is offline; do not persist cookies as a side effect
    document.update({"ok": True, "command": "info"})
    return _emit(document, args)


def _money(value: Any) -> str:
    return "-" if value is None else f"{value:.2f}"


def _render_cart(cart: dict[str, Any]) -> str:
    lines = [f"{cart.get('count', 0)} lines ({cart.get('item_count', 0)} items)"]
    for item in cart.get("items", []):
        lines.append(
            f"{str(item.get('article_number') or item.get('id', '')):>12}  "
            f"{item.get('quantity')} x {_money(item.get('price'))}  "
            f"{(item.get('name') or '')[:60]}"
        )
    lines.append(
        f"total (inc. VAT): {_money(cart.get('total_inc_vat'))} EUR"
    )
    return "\n".join(lines)


def _render(document: dict[str, Any]) -> str:
    command = document.get("command")
    if command == "search":
        lines = [f"{document['count']} results for {document['query']!r}"]
        for row in document["results"]:
            lines.append(
                f"{str(row.get('article_number') or row.get('id', '')):>12}  "
                f"{(row.get('name') or '')[:60]:<60}  {_money(row.get('price')):>8}"
            )
        return "\n".join(lines)

    if command == "show":
        product = document.get("product") or {}
        return "\n".join(
            [
                f"{product.get('article_number')}  {product.get('name')}",
                f"price: {_money(product.get('price'))} {product.get('currency') or ''}",
                f"in_stock: {product.get('in_stock')}",
                f"url: {product.get('url')}",
            ]
        )

    if command == "availability":
        lines = [f"{document.get('article_number')}: {document.get('count')} stores"]
        for row in document.get("stores", []):
            lines.append(f"{row.get('name')}: {row.get('status')} ({row.get('address')})")
        return "\n".join(lines)

    if command == "stores":
        return "\n".join(
            f"{row.get('name')} — {row.get('address')}" for row in document.get("stores", [])
        )

    if command == "cart":
        return _render_cart(document)

    if command in {"cart_add", "cart_set", "cart_remove", "cart_clear"}:
        header = command.replace("_", " ")
        return f"{header}\n{_render_cart(document.get('cart') or {})}"

    if command in {"auth_status", "auth_login"}:
        return "\n".join(
            [
                f"logged_in: {document.get('logged_in')}",
                f"name: {document.get('name')}",
                f"ikea_family: {document.get('is_ikea_family')}",
            ]
        )

    if command == "info":
        return "\n".join(
            [
                f"base_url: {document.get('base_url')}",
                f"config_dir: {document.get('config_dir')}",
                f"cookies: {'saved' if document.get('has_saved_cookies') else 'none'}",
                f"version: {document.get('version')}",
            ]
        )

    return json.dumps(document, ensure_ascii=False, indent=2)


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="ikeagr", description="IKEA Greece search, product, cart and delivery in the terminal")
    parser.add_argument(
        "--version", action="version", version=f"ikeagr {__version__}"
    )

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--json", action="store_true", help="one JSON document on stdout"
    )
    common.add_argument(
        "--timeout", type=float, default=30.0, metavar="SECONDS",
        help="per-request timeout (default: 30)",
    )
    common.add_argument(
        "-v", "--verbose", action="store_true", help="log requests on stderr"
    )
    common.add_argument(
        "--lang", choices=["el", "en"], default=None,
        help="site language: el (default, root) or en (/en/)",
    )

    sub = parser.add_subparsers(
        dest="command", required=True,
        metavar="{search,show,availability,stores,cart,auth,info}",
    )

    search = sub.add_parser("search", parents=[common], help="search www.ikea.gr")
    search.add_argument("query")
    search.add_argument(
        "-n", "--limit", type=int, default=10, help="max results (default: 10)"
    )
    search.add_argument(
        "--color", default=None, metavar="NAME",
        help="colour facet value, verbatim from the site (e.g. Διαφανές, Λευκό)",
    )
    search.set_defaults(func=cmd_search)

    show = sub.add_parser("show", parents=[common], help="show one product by article number or URL")
    show.add_argument("product")
    show.set_defaults(func=cmd_show)

    availability = sub.add_parser(
        "availability", parents=[common], help="per-store availability for one article"
    )
    availability.add_argument("product")
    availability.set_defaults(func=cmd_availability)

    stores = sub.add_parser("stores", parents=[common], help="list IKEA stores in Greece")
    stores.set_defaults(func=cmd_stores)

    cart = sub.add_parser("cart", parents=[common], help="guest cart: show (default), add, set, remove, clear")
    cart_sub = cart.add_subparsers(dest="cart_action", metavar="{add,set,remove,clear}")
    cart.set_defaults(func=cmd_cart)

    cart_add = cart_sub.add_parser("add", parents=[common], help="add units of an article (additive)")
    cart_add.add_argument("sku")
    cart_add.add_argument("--qty", type=int, default=1, help="units to add (default: 1)")
    cart_add.set_defaults(func=cmd_cart_add)

    cart_set = cart_sub.add_parser("set", parents=[common], help="set absolute quantity (0 removes)")
    cart_set.add_argument("sku")
    cart_set.add_argument("quantity", type=int)
    cart_set.set_defaults(func=cmd_cart_set)

    cart_remove = cart_sub.add_parser("remove", parents=[common], help="remove one cart line")
    cart_remove.add_argument("sku")
    cart_remove.set_defaults(func=cmd_cart_remove)

    cart_clear = cart_sub.add_parser("clear", parents=[common], help="remove every cart line")
    cart_clear.set_defaults(func=cmd_cart_clear)

    auth = sub.add_parser("auth", parents=[common], help="session state: status, import, logout")
    auth_sub = auth.add_subparsers(dest="auth_action", metavar="{status,import,logout}")
    auth.set_defaults(func=cmd_auth_status)

    auth_login = auth_sub.add_parser(
        "login", parents=[common],
        help="log in (password from --password-stdin or IKEAGR_PASSWORD)",
    )
    auth_login.add_argument("--email", default=None, help="account email (or IKEAGR_EMAIL)")
    auth_login.add_argument(
        "--password-stdin", action="store_true",
        help="read the password from stdin; never pass it in argv",
    )
    auth_login.add_argument(
        "--remember", action="store_true", help="ask the site for a persistent session"
    )
    auth_login.add_argument(
        "--account-type", choices=["Individual", "Business"], default="Individual",
    )
    auth_login.set_defaults(func=cmd_auth_login)

    auth_status = auth_sub.add_parser("status", parents=[common], help="is the saved session logged in?")
    auth_status.set_defaults(func=cmd_auth_status)

    auth_import = auth_sub.add_parser("import", parents=[common], help="import browser cookies (NAME=VALUE), validated before saving")
    auth_import.add_argument("--cookie", action="append", required=True, metavar="NAME=VALUE")
    auth_import.set_defaults(func=cmd_auth_import)

    auth_logout = auth_sub.add_parser("logout", parents=[common], help="clear locally saved cookies")
    auth_logout.set_defaults(func=cmd_auth_logout)

    info = sub.add_parser(
        "info", parents=[common], help="show configuration and session state"
    )
    info.set_defaults(func=cmd_info)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    force_json = "--json" in arguments
    parser = _build_parser()

    try:
        args = parser.parse_args(arguments)
    except SystemExit as exc:  # --help / --version
        return int(exc.code or 0)
    except UsageError as exc:
        return _fail(
            exc, None, code=exc.code, exit_code=EXIT_USAGE, force_json=force_json
        )

    try:
        return args.func(args)
    except UsageError as exc:
        return _fail(exc, args, code=exc.code, exit_code=EXIT_USAGE)
    except AuthRequired as exc:
        return _fail(exc, args, code=exc.code, exit_code=EXIT_AUTH)
    except SiteError as exc:
        return _fail(
            exc, args, code=exc.code, exit_code=exc.exit_code, details=exc.details
        )
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
    except Exception as exc:  # noqa: BLE001 - never traceback at an agent
        if getattr(args, "verbose", False):
            traceback.print_exc()
        return _fail(exc, args, code="internal_error", exit_code=EXIT_RUNTIME)


if __name__ == "__main__":
    raise SystemExit(main())
