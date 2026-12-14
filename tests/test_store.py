"""State storage tests: XDG override and 0600 files."""

from __future__ import annotations

import os

from ikeagr_cli import store


def test_cookies_round_trip_and_mode(tmp_path, monkeypatch):
    monkeypatch.setenv(store.CONFIG_DIR_ENV, str(tmp_path / "config"))
    cookies = [{"name": "sid", "value": "secret", "domain": "www.ikea.gr", "path": "/"}]
    store.save_cookies(cookies)
    assert store.load_cookies() == cookies
    assert os.stat(store.cookie_path()).st_mode & 0o777 == 0o600


def test_config_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv(store.CONFIG_DIR_ENV, str(tmp_path / "config"))
    store.save_config({"delivery": {"slot": 1}})
    assert store.load_config() == {"delivery": {"slot": 1}}


def test_missing_files_are_empty(tmp_path, monkeypatch):
    monkeypatch.setenv(store.CONFIG_DIR_ENV, str(tmp_path / "config"))
    assert store.load_cookies() == []
    assert store.load_config() == {}
