"""Live smoke tests against www.ikea.gr.

Opt-in, three tiers:

    IKEAGR_LIVE=1 pytest -m live                       # read-only: search, show, availability
    IKEAGR_LIVE=1 IKEAGR_LIVE_CART=1 pytest -m live    # + guest cart lifecycle (throwaway config dir)
    IKEAGR_LIVE=1 IKEAGR_LIVE_ACCOUNT=1 \
      IKEAGR_EMAIL=... IKEAGR_PASSWORD=... \
      pytest tests/test_live.py::test_account_login_logout_cart

The account test never touches a line it did not add: if the SKU is already in the
account cart it skips instead of removing the user's item, and it removes its own
line and logs out in `finally`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

import pytest

TERM = os.environ.get("IKEAGR_LIVE_TERM", "καναπές")
SKU = os.environ.get("IKEAGR_LIVE_SKU", "70455695")  # KALAS spoons, €0.49 by default

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("IKEAGR_LIVE") != "1",
        reason="set IKEAGR_LIVE=1",
    ),
]


def _run(*args: str, config_dir: str | None = None, extra_env: dict[str, str] | None = None) -> dict:
    env = dict(os.environ)
    env.pop("IKEAGR_PASSWORD", None)  # only the login call opts into the password
    if config_dir:
        env["IKEAGR_CONFIG_DIR"] = config_dir
    if extra_env:
        env.update(extra_env)
    completed = subprocess.run(
        [sys.executable, "-m", "ikeagr_cli", *args, "--json"],
        capture_output=True,
        text=True,
        timeout=180,
        env=env,
    )
    assert completed.returncode == 0, f"{args}: {completed.stdout} {completed.stderr}"
    assert "IKEAGR_PASSWORD" not in completed.stdout
    return json.loads(completed.stdout)


def test_search_schema():
    document = _run("search", TERM, "-n", "3")
    assert document["ok"] is True
    assert document["count"] == len(document["results"])
    assert 1 <= document["count"] <= 3
    assert len({row["id"] for row in document["results"]}) == document["count"]
    for row in document["results"]:
        assert row["id"] and row["name"]
        assert row["url"].startswith("http")


def test_show_and_availability_schema():
    shown = _run("show", SKU)
    assert shown["product"]["id"] == SKU
    assert shown["product"]["price"] is not None
    availability = _run("availability", SKU)
    assert availability["count"] == len(availability["stores"]) >= 1
    for row in availability["stores"]:
        assert row["name"] and row["status"]


@pytest.mark.skipif(
    os.environ.get("IKEAGR_LIVE_CART") != "1",
    reason="set IKEAGR_LIVE_CART=1 for the guest-cart lifecycle (throwaway config dir)",
)
def test_guest_cart_lifecycle():
    with tempfile.TemporaryDirectory() as config_dir:
        try:
            added = _run("cart", "add", SKU, "--qty", "1", config_dir=config_dir)
            assert added["resulting_quantity"] >= 1
            sku = added["sku"]
            set_doc = _run("cart", "set", sku, "2", config_dir=config_dir)
            assert set_doc["resulting_quantity"] == 2
            removed = _run("cart", "remove", sku, config_dir=config_dir)
            assert removed["removed"] is True
            empty = _run("cart", config_dir=config_dir)
            assert empty["count"] == 0
        finally:
            subprocess.run(
                [sys.executable, "-m", "ikeagr_cli", "cart", "clear"],
                capture_output=True,
                text=True,
                timeout=120,
                env={**os.environ, "IKEAGR_CONFIG_DIR": config_dir},
            )


ACCOUNT_GATE = pytest.mark.skipif(
    os.environ.get("IKEAGR_LIVE_ACCOUNT") != "1"
    or not os.environ.get("IKEAGR_EMAIL")
    or not os.environ.get("IKEAGR_PASSWORD"),
    reason="set IKEAGR_LIVE_ACCOUNT=1, IKEAGR_EMAIL and IKEAGR_PASSWORD",
)


def _remove_quietly(config_dir: str, sku: str) -> None:
    """Best-effort rollback: never fails the suite, never touches another line."""
    subprocess.run(
        [sys.executable, "-m", "ikeagr_cli", "cart", "remove", sku, "--json"],
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "IKEAGR_CONFIG_DIR": config_dir},
    )


@ACCOUNT_GATE
def test_account_login_logout_cart():
    """Login -> cart add -> cart remove -> logout, against the real account."""
    email = os.environ["IKEAGR_EMAIL"]
    password = os.environ["IKEAGR_PASSWORD"]
    with tempfile.TemporaryDirectory() as config_dir:
        added = False
        try:
            # The password travels through the environment, never argv.
            login = _run(
                "auth", "login", "--email", email,
                config_dir=config_dir, extra_env={"IKEAGR_PASSWORD": password},
            )
            assert login["logged_in"] is True
            assert login["command"] == "auth_login"

            status = _run("auth", "status", config_dir=config_dir)
            assert status["logged_in"] is True

            before = _run("cart", config_dir=config_dir)
            if any(item["id"] == SKU for item in before["items"]):
                pytest.skip(f"{SKU} is already in the account cart; refusing to touch it")

            try:
                added_doc = _run("cart", "add", SKU, "--qty", "1", config_dir=config_dir)
                added = True
                assert added_doc["sku"] == SKU
                assert added_doc["resulting_quantity"] >= 1
                assert any(item["id"] == SKU for item in added_doc["cart"]["items"])

                removed = _run("cart", "remove", SKU, config_dir=config_dir)
                added = False
                assert removed["removed"] is True
                assert all(item["id"] != SKU for item in removed["cart"]["items"])
            finally:
                if added:
                    _remove_quietly(config_dir, SKU)
        finally:
            _run("auth", "logout", config_dir=config_dir)
            after = _run("auth", "status", config_dir=config_dir)
            assert after["logged_in"] is False
