"""Google sign-in: login redirect, callback checks, session cookie, and the login wall."""
import base64
import json
import time
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from httpx import AsyncClient

from app import auth
from app.config import settings

CLIENT_ID = "client-123.apps.googleusercontent.com"


@pytest.fixture
def google(client, monkeypatch):
    """Signed-out client and a fake Google token endpoint; tests set the id_token claims it returns."""
    client.cookies.clear()
    fake = {"claims": {}, "requests": []}

    def handler(request: httpx.Request) -> httpx.Response:
        fake["requests"].append(dict(parse_qs(request.content.decode())))
        payload = base64.urlsafe_b64encode(json.dumps(fake["claims"]).encode()).rstrip(b"=").decode()
        return httpx.Response(200, json={"id_token": f"header.{payload}.signature", "access_token": "x"})

    real = httpx.AsyncClient
    monkeypatch.setattr(auth, "http_client", lambda: real(transport=httpx.MockTransport(handler)))
    return fake


async def _start_login(client: AsyncClient):
    res = await client.get("/api/auth/google")
    assert res.status_code == 302
    assert res.headers["cache-control"] == "no-store"
    query = {k: v[0] for k, v in parse_qs(urlparse(res.headers["location"]).query).items()}
    return query


def _good_claims(expected_nonce: str, **overrides):
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "exp": time.time() + 300,
        "nonce": expected_nonce,
        "email": "editor@example.com",
        "email_verified": True,
    }
    return {**claims, **overrides}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "SESSION_SECRET", "AUTH_ALLOWED_EMAILS"])
async def test_locked_when_any_setting_is_missing(client: AsyncClient, monkeypatch, name):
    monkeypatch.setattr(settings, name, [] if name == "AUTH_ALLOWED_EMAILS" else "")
    auth.check_config()
    client.cookies.set(auth.SESSION_COOKIE, await auth.issue_session("editor@example.com", 60))
    assert (await client.get("/api/projects")).status_code == 401
    page = await client.get("/api/auth/login")
    assert page.status_code == 503 and "not configured" in page.text
    assert (await client.get("/api/auth/google")).status_code == 503


@pytest.mark.asyncio
async def test_every_route_needs_a_session_except_the_public_ones(client: AsyncClient, google):
    from app.main import PUBLIC_PATHS, app
    assert PUBLIC_PATHS == {"/api/health", "/api/auth/login", "/api/auth/google", "/api/auth/callback", "/api/auth/me", "/api/auth/logout"}
    pairs = [(m, p) for p, ops in app.openapi()["paths"].items() for m in ops]
    pairs += [("get", p) for p in ("/", "/docs", "/redoc", "/openapi.json", "/assets/x.js", "/nope", "/api/auth/other")]
    pairs += [("options", "/api/projects"), ("head", "/")]
    checked = 0
    for method, path in pairs:
        if path in PUBLIC_PATHS:
            continue
        res = await client.request(method, path)
        assert res.status_code == 401, (method, path)
        assert res.headers["x-robots-tag"] == "noindex, nofollow", (method, path)
        checked += 1
    assert checked > 40


@pytest.mark.asyncio
async def test_signed_out_browser_gets_the_login_page(client: AsyncClient, google):
    for path in ("/", "/docs"):
        res = await client.get(path, headers={"Accept": "text/html"})
        assert res.status_code == 302 and res.headers["location"] == "/api/auth/login"
        assert res.headers["cache-control"] == "no-store"
    page = await client.get("/api/auth/login")
    assert page.status_code == 200 and 'href="/api/auth/google"' in page.text
    assert "set-cookie" not in page.headers  # viewing the page never disturbs a login in progress
    assert (await client.get("/api/auth/me")).json() == {"email": None, "is_admin": False}


@pytest.mark.asyncio
async def test_login_error_page_escapes_input(client: AsyncClient, google):
    res = await client.get("/api/auth/callback", params={"error": "<script>x</script>"})
    assert res.status_code == 403 and "<script>" not in res.text


@pytest.mark.asyncio
async def test_login_redirects_to_google_with_pkce(client: AsyncClient, google):
    query = await _start_login(client)
    assert query["client_id"] == CLIENT_ID
    assert query["code_challenge_method"] == "S256"
    assert query["scope"] == "openid email"
    assert query["state"] and query["nonce"] and query["code_challenge"]


@pytest.mark.asyncio
async def test_full_sign_in_then_sign_out(client: AsyncClient, google):
    query = await _start_login(client)
    google["claims"] = _good_claims(query["nonce"])

    res = await client.get("/api/auth/callback", params={"code": "auth-code", "state": query["state"]})
    assert res.status_code == 302 and res.headers["location"] == "/"
    assert res.headers["cache-control"] == "no-store"
    sent = google["requests"][0]
    assert sent["code"] == ["auth-code"] and sent["code_verifier"][0]

    projects = await client.get("/api/projects")
    assert projects.status_code == 200
    assert projects.headers["cache-control"] == "no-store"
    assert (await client.get("/api/auth/me")).json() == {"email": "editor@example.com", "is_admin": False}

    original_cookie = client.cookies.get(auth.SESSION_COOKIE)
    assert original_cookie
    assert (await client.get("/api/auth/logout")).headers["cache-control"] == "no-store"
    assert (await client.get("/api/projects")).status_code == 401
    client.cookies.set(auth.SESSION_COOKIE, original_cookie)
    assert (await client.get("/api/projects")).status_code == 401

    client.cookies.set(auth.SESSION_COOKIE, auth.sign({"email": "editor@example.com"}, 60))
    assert (await client.get("/api/projects")).status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("override", [
    {"aud": "someone-else"},
    {"iss": "https://evil.example"},
    {"nonce": "replayed"},
    {"exp": 1},
    {"email_verified": False},
    {"email": "stranger@example.com"},
])
async def test_callback_rejects_bad_identity(client: AsyncClient, google, override):
    query = await _start_login(client)
    google["claims"] = _good_claims(query["nonce"], **override)
    res = await client.get("/api/auth/callback", params={"code": "c", "state": query["state"]})
    assert res.status_code == 403
    assert (await client.get("/api/projects")).status_code == 401


@pytest.mark.asyncio
async def test_callback_rejects_wrong_or_missing_state(client: AsyncClient, google):
    query = await _start_login(client)
    google["claims"] = _good_claims(query["nonce"])
    assert (await client.get("/api/auth/callback", params={"code": "c", "state": "forged"})).status_code == 403
    assert (await client.get("/api/auth/callback", params={"code": "c", "state": "é"})).status_code == 403
    client.cookies.clear()
    assert (await client.get("/api/auth/callback", params={"code": "c", "state": query["state"]})).status_code == 403
    assert google["requests"] == []  # never exchanged a code without a valid state


@pytest.mark.asyncio
async def test_tampered_or_expired_session_is_refused(client: AsyncClient, google):
    good = await auth.issue_session("editor@example.com", 60)
    client.cookies.set(auth.SESSION_COOKIE, good)
    assert (await client.get("/api/projects")).status_code == 200

    client.cookies.set(auth.SESSION_COOKIE, good[:-1] + ("a" if good[-1] != "a" else "b"))
    assert (await client.get("/api/projects")).status_code == 401

    client.cookies.set(auth.SESSION_COOKIE, await auth.issue_session("editor@example.com", -1))
    assert (await client.get("/api/projects")).status_code == 401


@pytest.mark.asyncio
async def test_removing_email_from_allowlist_ends_session(client: AsyncClient, google, monkeypatch):
    client.cookies.set(auth.SESSION_COOKIE, await auth.issue_session("editor@example.com", 60))
    assert (await client.get("/api/projects")).status_code == 200
    monkeypatch.setattr(settings, "AUTH_ALLOWED_EMAILS", ["other@example.com"])
    assert (await client.get("/api/projects")).status_code == 401
    assert (await client.get("/api/auth/me")).json()["email"] is None


def _token(claims) -> str:
    return "h." + base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode() + ".s"


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [
    b"<html>", b"[]", b"{}", b'{"id_token": 5}', b'{"id_token": "nodots"}', b'{"id_token": "a.%%%.c"}',
    json.dumps({"id_token": _token([])}).encode(),
    json.dumps({"id_token": _token({"exp": None})}).encode(),
])
async def test_malformed_google_response_is_403(client: AsyncClient, google, monkeypatch, body):
    query = await _start_login(client)
    real = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body))
    monkeypatch.setattr(auth, "http_client", lambda: real(transport=transport))
    res = await client.get("/api/auth/callback", params={"code": "c", "state": query["state"]})
    assert res.status_code == 403
    assert auth.SESSION_COOKIE not in res.cookies


@pytest.mark.asyncio
async def test_unreachable_google_is_502(client: AsyncClient, google, monkeypatch):
    query = await _start_login(client)

    def fail(request):
        raise httpx.ConnectTimeout("down")

    real = httpx.AsyncClient
    monkeypatch.setattr(auth, "http_client", lambda: real(transport=httpx.MockTransport(fail)))
    res = await client.get("/api/auth/callback", params={"code": "c", "state": query["state"]})
    assert res.status_code == 502
    assert auth.SESSION_COOKIE not in res.cookies


@pytest.mark.asyncio
async def test_welcome_is_static_public_and_session_independent(client: AsyncClient, google, monkeypatch):
    async def unexpected_identity(_request):
        pytest.fail("Static welcome must not resolve a session")

    monkeypatch.setattr(auth, "resolve_session_email", unexpected_identity)
    pages = {
        "/welcome/": "text/html",
        "/welcome/research.jpg": "image/jpeg",
        "/welcome/script.jpg": "image/jpeg",
        "/welcome/timeline.jpg": "image/jpeg",
        "/robots.txt": "text/plain",
        "/sitemap.xml": "application/xml",
    }
    for path, content_type in pages.items():
        first = await client.get(path, headers={"Accept": "text/html"})
        assert first.status_code == 200
        assert first.headers["content-type"].startswith(content_type)
        assert first.headers["x-content-type-options"] == "nosniff"
        assert "default-src 'none'" in first.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in first.headers["content-security-policy"]
        assert "set-cookie" not in first.headers
        assert "x-robots-tag" not in first.headers
        # Even an invalid login cookie cannot change the bytes or trigger identity resolution.
        client.cookies.set(auth.SESSION_COOKIE, "invalid")
        second = await client.get(path)
        client.cookies.clear()
        assert second.status_code == 200
        assert second.content == first.content
        head = await client.head(path)
        assert head.status_code == 200 and not head.content
        if content_type == "text/html":
            assert "https://pulse.signalworklabs.dev/welcome/" in first.text
            assert '<script' not in first.text
            assert 'Fictional sample' in first.text
            assert 'href="/api/auth/login"' in first.text
        elif content_type == "image/jpeg":
            assert first.content[:2] == b"\xff\xd8"
        elif content_type == "text/plain":
            assert first.text.splitlines() == [
                "User-agent: *", "Disallow: /",
                "Allow: /welcome/$",
                "Allow: /welcome/research.jpg$",
                "Allow: /welcome/script.jpg$",
                "Allow: /welcome/timeline.jpg$",
                "Allow: /robots.txt$",
                "Allow: /sitemap.xml$", "",
                "Sitemap: https://pulse.signalworklabs.dev/sitemap.xml",
            ]
        else:
            urls = ET.fromstring(first.content).findall("{*}url/{*}loc")
            assert [url.text for url in urls] == ["https://pulse.signalworklabs.dev/welcome/"]


@pytest.mark.asyncio
async def test_welcome_does_not_open_other_paths_or_methods(client: AsyncClient, google):
    for path in ("/welcome/index.html", "/welcome/private.jpg", "/welcome/research.jpg/extra",
                 "/assets/private.js", "/api/projects", "/openapi.json", "/"):
        res = await client.get(path)
        assert res.status_code == 401 and res.headers["cache-control"] == "no-store", path
        assert res.headers["x-robots-tag"] == "noindex, nofollow", path
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        for path in ("/welcome/", "/welcome/research.jpg", "/robots.txt", "/sitemap.xml"):
            res = await client.request(method, path)
            assert res.status_code == 401, (method, path)
            assert res.headers["x-robots-tag"] == "noindex, nofollow"
    res = await client.get("/", headers={"Accept": "text/html"})
    assert res.status_code == 302 and res.headers["location"] == "/api/auth/login"
    assert res.headers["x-robots-tag"] == "noindex, nofollow"
    login = await client.get("/api/auth/login")
    assert login.status_code == 200
    assert login.headers["x-robots-tag"] == "noindex, nofollow"


@pytest.mark.asyncio
async def test_signed_in_workspace_is_not_indexable(client: AsyncClient, google):
    client.cookies.set(auth.SESSION_COOKIE, await auth.issue_session("editor@example.com", 60))
    private_api = await client.get("/api/projects")
    assert private_api.status_code == 200
    assert private_api.headers["x-robots-tag"] == "noindex, nofollow"
    assert private_api.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_missing_public_files_remain_noindex(client: AsyncClient, google, monkeypatch, tmp_path):
    from app import main
    monkeypatch.setattr(main, "FRONTEND_DIST", tmp_path / "missing-dist")
    monkeypatch.setattr(main, "FRONTEND_DIR", tmp_path / "missing-source")
    for path in ("/welcome/", "/welcome/research.jpg", "/robots.txt", "/sitemap.xml"):
        res = await client.get(path)
        assert res.status_code == 404
        assert res.headers["x-robots-tag"] == "noindex, nofollow"
