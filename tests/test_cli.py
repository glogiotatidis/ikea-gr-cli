"""Offline CLI contract tests: exit codes, JSON, rendering."""

from __future__ import annotations

import json
from unittest import mock

from ikeagr_cli import cli


def test_help_lists_commands(capsys):
    assert cli.main(["--help"]) == 0
    out = capsys.readouterr().out
    for name in ("search", "show", "cart", "auth", "info"):
        assert name in out


def test_version(capsys):
    assert cli.main(["--version"]) == 0
    assert "ikeagr" in capsys.readouterr().out


def test_missing_command_is_usage_error(capsys):
    assert cli.main([]) == 2
    document = json.loads(capsys.readouterr().out)
    assert document["ok"] is False
    assert document["error"]["code"] == "usage"


def test_blank_query_is_usage_error(capsys):
    assert cli.main(["search", "   ", "--json"]) == 2
    document = json.loads(capsys.readouterr().out)
    assert document["error"]["code"] == "invalid_query"


def test_zero_limit_is_usage_error(capsys):
    assert cli.main(["search", "widget", "-n", "0", "--json"]) == 2
    document = json.loads(capsys.readouterr().out)
    assert document["error"]["code"] == "invalid_query"


def test_invalid_product_is_usage_error(capsys):
    assert cli.main(["show", "not a product!!", "--json"]) == 2
    document = json.loads(capsys.readouterr().out)
    assert document["error"]["code"] == "invalid_product"


def test_negative_quantity_is_usage_error(capsys):
    assert cli.main(["cart", "set", "70455695", "-1", "--json"]) == 2
    document = json.loads(capsys.readouterr().out)
    assert document["error"]["code"] == "invalid_quantity"


def test_usage_error_is_json_even_on_a_tty(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    assert cli.main(["search", "", "--json"]) == 2
    document = json.loads(capsys.readouterr().out)
    assert document["error"]["code"] == "invalid_query"


def test_search_is_json_when_piped(capsys):
    client = mock.Mock()
    client.search.return_value = [
        {
            "id": "79561663",
            "article_number": "795.616.63",
            "name": "KLIPPAN διθέσιος καναπές",
            "brand": "KLIPPAN",
            "price": 281.0,
            "original_price": 281.0,
            "currency": "EUR",
            "category": "Διθέσιοι καναπέδες",
            "url": "https://www.ikea.gr/proioda/klippan-dithesios-kanapes/79561663/",
            "image": None,
            "available": True,
        }
    ]
    with mock.patch.object(cli, "build_client", return_value=client):
        assert cli.main(["search", "καναπές", "-n", "1"]) == 0
    client.search.assert_called_once_with("καναπές", limit=1, color=None)
    client.close.assert_called_once()
    document = json.loads(capsys.readouterr().out)
    assert document["ok"] is True
    assert document["command"] == "search"
    assert document["lang"] == "el"
    assert document["count"] == len(document["results"]) == 1
    assert document["color"] is None


def test_search_passes_colour_facet(capsys):
    client = mock.Mock()
    client.search.return_value = []
    with mock.patch.object(cli, "build_client", return_value=client):
        assert cli.main(["search", "MOSSLANDA", "--color", "Διαφανές", "--json"]) == 0
    client.search.assert_called_once_with("MOSSLANDA", limit=10, color="Διαφανές")
    document = json.loads(capsys.readouterr().out)
    assert document["color"] == "Διαφανές"
    assert document["count"] == 0


def test_cart_add_mocked(capsys):
    client = mock.Mock()
    client.cart_add.return_value = {
        "sku": "70455695",
        "requested_quantity": 2,
        "resulting_quantity": 2,
        "cart": {"count": 1, "item_count": 2, "items": []},
    }
    with mock.patch.object(cli, "build_client", return_value=client):
        assert cli.main(["cart", "add", "704.556.95", "--qty", "2", "--json"]) == 0
    client.cart_add.assert_called_once_with("70455695", quantity=2)
    document = json.loads(capsys.readouterr().out)
    assert document["command"] == "cart_add"
    assert document["resulting_quantity"] == 2


def test_auth_required_exits_three(capsys):
    client = mock.Mock()
    client.search.side_effect = cli.AuthRequired()
    with mock.patch.object(cli, "build_client", return_value=client):
        assert cli.main(["search", "widget", "--json"]) == 3
    document = json.loads(capsys.readouterr().out)
    assert document["error"]["code"] == "auth_required"


def test_auth_login_requires_password(monkeypatch, capsys):
    monkeypatch.delenv("IKEAGR_PASSWORD", raising=False)
    assert cli.main(["auth", "login", "--email", "a@b.gr", "--json"]) == 2
    document = json.loads(capsys.readouterr().out)
    assert document["error"]["code"] == "password_required"


def test_auth_login_requires_email(monkeypatch, capsys):
    monkeypatch.delenv("IKEAGR_EMAIL", raising=False)
    monkeypatch.setenv("IKEAGR_PASSWORD", "x")
    assert cli.main(["auth", "login", "--json"]) == 2
    document = json.loads(capsys.readouterr().out)
    assert document["error"]["code"] == "invalid_email"


def test_auth_login_reads_password_from_stdin(monkeypatch, capsys):
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("s3cret\n"))
    client = mock.Mock()
    client.login.return_value = {
        "logged_in": True,
        "name": "Γιώργος",
        "is_ikea_family": True,
        "points_balance": 0,
        "is_business": False,
        "company_name": None,
    }
    with mock.patch.object(cli, "build_client", return_value=client):
        assert cli.main(
            ["auth", "login", "--email", "a@b.gr", "--password-stdin", "--json"]
        ) == 0
    client.login.assert_called_once_with(
        "a@b.gr", "s3cret", account_type="Individual", remember=False
    )
    out = capsys.readouterr().out
    assert "s3cret" not in out
    document = json.loads(out)
    assert document["ok"] is True
    assert document["logged_in"] is True


def test_info_is_offline_and_json(capsys):
    client = mock.Mock()
    client.info.return_value = {
        "base_url": "https://www.ikea.gr",
        "config_dir": "/tmp/config",
        "cookie_file": "/tmp/config/cookies.json",
        "has_saved_cookies": False,
        "version": "0.1.0",
        "user_agent": "test",
    }
    with mock.patch.object(cli, "build_client", return_value=client):
        assert cli.main(["info", "--json"]) == 0
    document = json.loads(capsys.readouterr().out)
    assert document["command"] == "info"
    assert document["ok"] is True
