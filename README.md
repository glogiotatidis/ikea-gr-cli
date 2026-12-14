# ikeagr-cli

IKEA Greece (`www.ikea.gr`) search, product, store availability and guest cart in the terminal. Agent-first: one JSON document per command, stable exit codes, no prompts.

Greek is the default locale at the site root (`/`, `/apotelesmata-anazitisis/`, `/proioda/<slug>/<id>/`); English lives under `/en/` (`/en/search-results/`, `/en/products/<slug>/<id>/`, `/en/cart/`, `/en/stores/`). `--lang el|en` picks one. Site text is preserved verbatim (UTF-8, Greek included).

## Install

```bash
pipx install .
# or from a checkout
python -m venv .venv && . .venv/bin/pip install -e ".[dev]"
ikeagr --version
```

## Quickstart

```bash
ikeagr search "καναπές" -n 5
ikeagr show 795.616.63
ikeagr availability 79561663
ikeagr cart add 70455695 --qty 1
ikeagr cart
ikeagr cart remove 70455695
```

`--json` may go on the command or its subcommand. When stdout is not a TTY, JSON is the default.

## Commands

| Command | What it does |
|---|---|
| `ikeagr search QUERY [-n N] [--lang el\|en] [--color NAME]` | product search (site order, newest page fetched as needed); `--color` applies the site's χρώμα facet verbatim (`Διαφανές`, `Λευκό`, …) |
| `ikeagr show PRODUCT [--lang el\|en]` | product detail; PRODUCT is an article number (`79561663`, `795.616.63`) or a product URL |
| `ikeagr availability PRODUCT [--lang el\|en]` | per-store availability for one article |
| `ikeagr stores [--lang el\|en]` | store list with addresses |
| `ikeagr cart [--lang el\|en]` | show the guest cart |
| `ikeagr cart add SKU [--qty N]` | add N units (additive) |
| `ikeagr cart set SKU QTY` | set absolute quantity; `0` removes the line |
| `ikeagr cart remove SKU` | remove one line |
| `ikeagr cart clear` | remove every line |
| `ikeagr auth login --email E (--password-stdin\|IKEAGR_PASSWORD)` | log in; the site's form endpoint works (its invisible reCAPTCHA is served with `disabled: true`); password is never stored or echoed |
| `ikeagr auth status` | login state from the site's user-context endpoint |
| `ikeagr auth import --cookie NAME=VALUE [--cookie ...]` | import a browser session cookie pair, validated before saving |
| `ikeagr auth logout` | clear locally saved cookies |
| `ikeagr info` | base URL, config dir, saved-cookie state, version (no network) |

Cart commands take an article number (dotted or not) — `704.556.95` and `70455695` are the same SKU. The cart is a **guest cart**: no login needed, it lives in the session cookie the site sets on the first add. Checkout and payment are deliberately not implemented; the CLI stops at the cart. Login itself is not implemented (the form is captcha-challenged); `auth import` is the recovery path for a logged-in browser session.

## JSON

Numbers are numbers, counts equal array lengths, a missing site value is `null`. Prices are EUR floats (`281.0` means €281.00; Greek display `1.234,56 €` is normalized at parse time).

`search`:

```json
{
  "ok": true, "command": "search", "query": "καναπές", "lang": "el", "count": 1,
  "results": [
    {"id": "79561663", "article_number": "795.616.63", "name": "KLIPPAN διθέσιος καναπές",
     "brand": "KLIPPAN", "price": 281.0, "original_price": 281.0, "currency": "EUR",
     "category": "Διθέσιοι καναπέδες",
     "url": "https://www.ikea.gr/proioda/klippan-dithesios-kanapes/79561663/",
     "image": "https://ikeagreece.akamaized.net/images/370x370/7/variantimages/79010614/0.jpg",
     "available": true}
  ]
}
```

`show` → `{ok, command, product: {id, article_number, name, brand, price, original_price, currency, category, breadcrumb, url, image, images, in_stock, description}}`.

`availability` → `{ok, command, id, article_number, count, stores: [{name, address, status}]}` — `status` is the site's own label (e.g. `Διαθέσιμο`), preserved verbatim.

`stores` → `{ok, command, lang, count, stores: [{name, address}]}`.

`cart`:

```json
{
  "ok": true, "command": "cart", "count": 1, "item_count": 2,
  "items": [
    {"id": "70455695", "article_number": "704.556.95", "name": "κουτάλι, 4 τεμ.",
     "brand": "KALAS", "category": "Αξεσουάρ φαγητού για μωρά", "price": 0.49,
     "quantity": 2, "line_total": 0.98,
     "url": "https://www.ikea.gr/proioda/.../70455695",
     "image": "https://ikeagreece.akamaized.net/variantimages/70455695/0.JPG"}
  ],
  "subtotal_ex_vat": 0.81, "vat_amount": 0.19, "total_inc_vat": 1.0,
  "currency": "EUR", "shipping_calculated": false
}
```

`count` is line count, `item_count` is total units. `shipping_calculated` is `false` while the site shows “Έξοδα αποστολής: Δεν έχουν υπολογιστεί”.

Mutations return the post-mutation cart under `cart` (read-after-write; the mutation responses' own summaries are stale — see Notes):

- `cart add` → `{ok, command: "cart_add", sku, requested_quantity, resulting_quantity, cart}`
- `cart set` → `{ok, command: "cart_set", sku, previous_quantity, requested_quantity, resulting_quantity, cart}`
- `cart remove` → `{ok, command: "cart_remove", sku, removed, cart}`
- `cart clear` → `{ok, command: "cart_clear", removed_count, cart}`

`auth status` → `{ok, command: "auth_status", logged_in, name, is_ikea_family, points_balance, is_business, company_name}`.

`info` → `{ok, command, base_url, config_dir, cookie_file, has_saved_cookies, version, user_agent}`.

Errors (stdout in JSON mode, stderr otherwise):

```json
{"ok": false, "error": {"code": "invalid_query", "message": "search query must not be blank"}}
```

Rules: zero search results is a success (`count: 0`, exit 0); unknown product is `product_not_found` (exit 1).

## Exit codes

| Code | Meaning |
|---|---|
| 0 | success (including zero search results) |
| 1 | runtime/parse/business failure (`parse_error`, `product_not_found`, `cart_add_failed`, `cart_item_not_found`, `no_results` n/a) |
| 2 | usage / validation (`invalid_query`, `invalid_product`, `invalid_quantity`, `invalid_cookie`, `usage`) |
| 3 | login required or rejected (`auth_required`, `login_failed`) |
| 4 | network / upstream HTTP (`network_error`, `upstream_status`) |
| 130 | interrupted |

## Notes that cost time to learn

- The old `/gr/el/` paths 404. Greek is the root; English is `/en/`.
- Search results are server-rendered tiles; each tile carries a `data-product-data` JSON blob (price, title, category) — that blob, not the visible price text, is the source. Pagination is `pg=N&endlessajax=true` on the `$component=...Search.Index` URL printed in the page.
- Searching an exact article number redirects to the product page; `search` returns that one product.
- Bare article numbers resolve at `/proioda/<id>/` in Greek. English bare-id URLs land on a listing page and English article/brand search does not index every Greek variant, so `show --lang en <id>` resolves the Greek product page (and prefers its English URL when brand search finds the variant; otherwise the Greek page is returned).
- `Cart.Add` is a form POST (`sku`, `quantity`) to `/ajax/Atcom.Sites.Ikea.Components.Cart.Add/`; it sets the guest session cookies. `Cart.Update`/`Cart.Remove`/`Cart.Clear` are JSON POSTs to `/?$component=Atcom.Sites.Ikea.Components.Cart.*` carrying the row's whole `data-item` object from the cart page (with `Quantity` mutated; remove sends `0`).
- Search tiles can carry a **stale price**: MÅLERÅS ράφι 75 cm (`00446237`) lists `21.00` in the search payload while the product page has `14.00` on offer from `21.00`. Treat `show` as the price of record; `show` exposes both `price` and `original_price`.
- Mutation responses return a **stale** `CartItemSummary` (previous quantity). Always read the cart page back — the CLI does, and reports `resulting_quantity` from the re-read.
- The colour facet is a plain GET parameter: `Color=<label>` (labels are the site's own: `Λευκό`, `Γκρι`, `Μπεζ`, `Μαύρο`, `Πράσινο`, `Kaφέ`, `Διαφανές`, …). `MOSSLANDA&Color=Διαφανές` returns zero products; the transparent picture ledge is MELLÖSA `604.462.39`. `--color` is how you check a finish instead of guessing from names (MOSSLANDA tiles never name their finish).
- `ClientContext.Index/?type=User` answers only to POST (GET returns the soft-404 page with HTTP 200). That endpoint — not the login response body and not the `/account/` URL — is the only proof of a session.
- Login is a plain form POST to `/account/login/?$component=...Account.Login` with `AccountType`, `Email`, `Password`, `RememberMe`; the page's invisible reCAPTCHA (`sitekey` present) is `disabled: true`, so no token is needed. The response is the account HTML page, not JSON.
- The guest cart lives in the CLI's cookie jar (`cookies.json`), so it is **not** the cart in your browser. Log in first (`auth login`) to write into the account cart; a browser that is logged into the same account sees it after a reload.
- Availability comes from `ProductDetail.StoresAvailability/?sku=<id>` (HTML fragment).
- Akamai fingerprints the TLS/HTTP2 stack, not the headers: from a GitHub-hosted runner the stdlib client got `403` while `curl_cffi` with `impersonate="chrome"` got `200` from the same IP. `pip install -e ".[impersonate]"` (or `pip install curl-cffi`) switches `_http.py` to browser impersonation; `IKEAGR_IMPERSONATE=0` forces the stdlib path. Without the extra nothing changes — residential addresses work with stdlib alone.
- Live workflows install the `impersonate` extra, so the daily runs really execute search/login/cart on hosted runners. They still probe first: if even impersonation is refused, the step warns and skips instead of failing, and `IKEAGR_RUNNER` points the job at a self-hosted runner.

## Layout

```
ikeagr_cli/_http.py     transport and cookie jar (stdlib urllib)
ikeagr_cli/parse.py     pure HTML/JSON -> dict normalization (BeautifulSoup)
ikeagr_cli/store.py     config dir, 0600 files
ikeagr_cli/api.py       endpoints, workflows, coded errors
ikeagr_cli/cli.py       argparse, JSON/table rendering, exit codes
tests/                   offline first; live tests are opt-in
```

If the markup changes, touch `parse.py`. If an endpoint or form changes, touch `api.py`. The CLI surface stays put.

## Tests

```bash
pytest                                                  # offline; no network
IKEAGR_LIVE=1 pytest -m live                            # read-only live smoke
IKEAGR_LIVE=1 IKEAGR_LIVE_CART=1 pytest -m live tests/test_live.py  # guest-cart lifecycle in a throwaway config dir
IKEAGR_LIVE=1 IKEAGR_LIVE_ACCOUNT=1 IKEAGR_EMAIL=... IKEAGR_PASSWORD=... \
  pytest tests/test_live.py::test_account_login_logout_cart          # real account: login, add, remove, logout
```

CI: `.github/workflows/tests.yml` (offline matrix + packaging), `live.yml` (daily read-only, needs the repository variable `IKEAGR_LIVE_TERM`), `account.yml` (daily login → cart add → cart remove → logout, needs the repository secrets `IKEAGR_EMAIL` and `IKEAGR_PASSWORD`; use a dedicated account, and note that GitHub masks secret values in logs).

## Security

- `*.har`, `cookies.json`, `session.json`, `.env` are git-ignored.
- No password is stored: `auth login` accepts it only via `--password-stdin` or `IKEAGR_PASSWORD`, sends it once, and never logs it. Session cookies live in `~/.config/ikeagr-cli/cookies.json` (mode 0600) and are never printed.
- Respect the site: a handful of requests per task, no bulk scraping, no checkout automation.
