from collections.abc import Callable

from fastapi.testclient import TestClient

from app.modules.coolify.module import dashboard_url
from app.users.models import User


def test_coolify_status_requires_login(client: TestClient) -> None:
    assert client.get("/api/tools/coolify/status").status_code == 401


def test_coolify_needs_its_dashboard_address_and_digitalocean_its_token(
    client: TestClient, make_user: Callable[..., User], login: Callable[[str], None]
) -> None:
    make_user("admin@example.com", is_superuser=True)
    login("admin@example.com")

    status = client.get("/api/tools/coolify/status").json()
    assert status["configured"] is False
    assert status["missing_system_credentials"] == ["coolify_url"]
    # Superusers have every key in System settings, so that's the only place mentioned.
    assert status["message"] == "Add the Coolify dashboard address in System settings."

    # The dashboard is shared, so an administrator sets it once in System settings.
    r = client.put(
        "/api/credentials/system/coolify_url", json={"value": "https://coolify.example.edu"}
    )
    assert r.status_code == 200
    assert client.get("/api/tools/coolify/status").json()["configured"] is True

    # The DigitalOcean token is its own tool's, and personal: each user adds their own.
    do = client.get("/api/tools/digitalocean/status").json()
    assert (do["configured"], do["missing_user_credentials"]) == (False, ["digitalocean_token"])
    r = client.put(
        "/api/credentials/me/digitalocean_token", json={"value": "dop_v1_abcdefghijklmnop"}
    )
    assert r.status_code == 200
    assert client.get("/api/tools/digitalocean/status").json()["configured"] is True


def test_coolify_status_tells_regular_users_where_each_key_goes(
    client: TestClient, make_user: Callable[..., User], login: Callable[[str], None]
) -> None:
    make_user("instructor@example.com")
    login("instructor@example.com")

    message = client.get("/api/tools/coolify/status").json()["message"]
    assert (
        message == "An administrator needs to add the Coolify dashboard address in System settings."
    )
    message = client.get("/api/tools/digitalocean/status").json()["message"]
    assert message == "Add your DigitalOcean API token on your Account page (API keys tab)."


def test_dashboard_address_is_tidied() -> None:
    assert dashboard_url("coolify.example.edu/") == "https://coolify.example.edu"
    assert dashboard_url(" https://coolify.example.edu ") == "https://coolify.example.edu"
    assert dashboard_url("http://203.0.113.5:8000/") == "http://203.0.113.5:8000"


def test_status_lists_every_key_the_tool_uses(
    client: TestClient, make_user: Callable[..., User], login: Callable[[str], None]
) -> None:
    make_user("admin@example.com", is_superuser=True)
    login("admin@example.com")
    refs = client.get("/api/tools/coolify/status").json()["credentials"]
    assert [(r["key"], r["scope"], r["required"]) for r in refs] == [
        ("coolify_url", "system", True),
        ("coolify_token", "user", False),
    ]
    # ...also once everything is set, so the keys can still be changed.
    client.put("/api/credentials/system/coolify_url", json={"value": "https://coolify.test"})
    status = client.get("/api/tools/coolify/status").json()
    assert status["configured"] is True
    assert len(status["credentials"]) == 2
