---
name: ikeagr
description: Search IKEA Greece (www.ikea.gr), inspect products and store availability, and manage the guest cart from the terminal. Use when the user asks to find an IKEA product, check its price or store stock in Greece, or add/remove items in their IKEA.gr cart; every command supports --json.
---

# ikeagr

`ikeagr` is an agent-first CLI for [www.ikea.gr](https://www.ikea.gr). It never prompts: pass
flags or environment variables, read one JSON document, and branch on the exit code.

## Commands

```bash
ikeagr search "καναπές" -n 5 --json        # Greek by default; --lang en for English
ikeagr search MOSSLANDA --color Διαφανές --json   # site colour facet, verbatim label
ikeagr show 795.616.63 --json               # article number (dotted or not) or product URL
ikeagr availability 79561663 --json         # per-store stock labels
ikeagr stores --json
ikeagr cart --json                          # guest cart (no login needed)
ikeagr cart add 70455695 --qty 1 --json
ikeagr cart set 70455695 2 --json           # absolute quantity; 0 removes
ikeagr cart remove 70455695 --json
ikeagr cart clear --json
ikeagr auth login --email you@example.com --password-stdin --json   # password via stdin only
ikeagr auth status --json                   # logged_in comes from the site, not local files
ikeagr info --json
```

## Reading the JSON

- `search` → `{ok, command, query, lang, count, results: [{id, article_number, name, brand, price, original_price, currency, category, url, image, available}]}`.
  `count` equals `results.length`; zero results is a success with `count: 0`. Use `id` (8-digit article number, leading zeros kept) in later commands.
- `show` → `{ok, command, product: {id, article_number, name, brand, price, original_price, currency, category, breadcrumb, url, image, images, in_stock, description}}`.
- `availability` → `{ok, command, id, article_number, count, stores: [{name, address, status}]}` — `status` is the site's Greek label verbatim (e.g. `Διαθέσιμο`).
- `cart` → `{ok, command, count, item_count, items: [{id, article_number, name, brand, category, price, quantity, line_total, url, image}], subtotal_ex_vat, vat_amount, total_inc_vat, currency, shipping_calculated}`.
- Mutations (`cart_add`/`cart_set`/`cart_remove`/`cart_clear`) → the mutation fields (`sku`, `requested_quantity`, `resulting_quantity`, `previous_quantity`, `removed`, `removed_count`) plus the post-mutation `cart` object. Trust `resulting_quantity`/`cart`, never the requested delta — the site's own mutation responses carry stale quantities.
- Errors are `{"ok": false, "error": {code, message, details?}}`; exit codes are 0 success, 1 runtime/parse/business, 2 usage, 3 login required, 4 network, 130 interrupted.

## Rules for assistants

- Use `--json` and parse stdout; do not scrape the table.
- Product names often omit the finish. To check a colour, pass the site's own facet label to `search --color` (`Διαφανές`, `Λευκό`, `Μαύρο`, …) instead of guessing from the name; zero results means that finish does not exist for that range.
- Do not invent prices, stock, or totals. A missing field is `null`; `price` is a EUR number.
- Listing prices can lag a price change or an offer; when the exact price matters, confirm with `show <id>` (`price` plus `original_price` reveals an active offer).
- Confirm with the user before `cart remove` (one line) or `cart clear` (all lines) — there is no prompt and no checkout.
- A blank search or a non-article product string is a usage error (exit 2); retry with a real term / the 8-digit article number from a search result.
- `auth login` takes the password from stdin (`--password-stdin`) or `IKEAGR_PASSWORD`; never put it in argv and never print it. `auth status` is the proof of session; `auth import --cookie NAME=VALUE` imports a browser cookie and validates it before saving.
- The cart is per session: an anonymous `cart add` writes into the CLI's guest cart, which a browser will not show. Log in first when the user expects items in their account cart.
- The cart is a guest cart persisted in `~/.config/ikeagr-cli/cookies.json` (mode 0600, override `IKEAGR_CONFIG_DIR`). Do not share that file.
- Respect the site: a handful of searches per request, no bulk scraping, no checkout/payment (deliberately unsupported).

## Install

```bash
pipx install .
```

State lives in `~/.config/ikeagr-cli/` (override `IKEAGR_CONFIG_DIR`).
