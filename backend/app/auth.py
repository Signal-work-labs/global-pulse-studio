"""Google sign-in: OAuth 2.0 Authorization Code flow with PKCE, via OpenID Connect.

The id_token comes straight from Google's token endpoint over TLS, so per OIDC Core 3.1.3.7 its claims are
trusted without a signature check; iss, aud, exp, nonce and email_verified are still validated. Session and
login-state cookies are separate: session cookies use opaque tokens backed by revocable database rows,
while login state remains HMAC-signed.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import logging
import secrets
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from sqlalchemy import delete
from sqlalchemy.orm import Mapped, mapped_column

from app.config import settings
from app.database import Base, AsyncSessionLocal

log = logging.getLogger(__name__)

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = {"accounts.google.com", "https://accounts.google.com"}
SESSION_COOKIE = "gps_session"
STATE_COOKIE = "gps_oauth"
STATE_SECONDS = 600

router = APIRouter(prefix="/api/auth", tags=["Auth"])


def missing_settings() -> List[str]:
    return [
        name for name, value in (
            ("GPS_GOOGLE_CLIENT_ID", settings.GOOGLE_CLIENT_ID),
            ("GPS_GOOGLE_CLIENT_SECRET", settings.GOOGLE_CLIENT_SECRET),
            ("GPS_SESSION_SECRET", settings.SESSION_SECRET),
            ("GPS_AUTH_ALLOWED_EMAILS", settings.AUTH_ALLOWED_EMAILS),
        ) if not value
    ]


def configured() -> bool:
    return not missing_settings()


def check_config() -> None:
    if not configured():
        log.error("Google sign-in is not configured, so the app is locked. Missing: %s", ", ".join(missing_settings()))


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _mac(body: str) -> str:
    return _b64(hmac.new(settings.SESSION_SECRET.encode(), body.encode(), hashlib.sha256).digest())


def sign(payload: Dict[str, Any], seconds: float) -> str:
    body = _b64(json.dumps({**payload, "exp": time.time() + seconds}).encode())
    return f"{body}.{_mac(body)}"


def unsign(token: Optional[str]) -> Optional[Dict[str, Any]]:
    """The payload of a cookie this server signed and that has not expired, else None."""
    if not token or "." not in token:
        return None
    body, mac = token.rsplit(".", 1)
    if not hmac.compare_digest(mac.encode(), _mac(body).encode()):
        return None
    try:
        data = json.loads(_unb64(body))
    except ValueError:
        return None
    return data if data.get("exp", 0) > time.time() else None


def _allowed(email: str) -> bool:
    return email.lower() in {e.lower() for e in settings.AUTH_ALLOWED_EMAILS}


def is_admin(email: Optional[str]) -> bool:
    return bool(email) and email.lower() in {e.lower() for e in settings.ADMIN_EMAILS}


def require_admin(request: Request) -> None:
    """Deleting shared work (projects, facts, images, feeds) is for admins only."""
    if not is_admin(session_email(request)):
        raise HTTPException(status_code=403, detail="Only an admin can delete this. Ask an admin listed in GPS_ADMIN_EMAILS.")


class BrowserSession(Base):
    __tablename__ = "browser_sessions"

    token_hash: Mapped[str] = mapped_column(primary_key=True)
    email: Mapped[str]
    expires_at: Mapped[float] = mapped_column(index=True)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def issue_session(email: str, seconds: int) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    async with AsyncSessionLocal() as db:
        await db.execute(delete(BrowserSession).where(BrowserSession.expires_at <= now))
        db.add(BrowserSession(token_hash=_token_hash(token), email=email, expires_at=now + seconds))
        await db.commit()
    return token


def _request_token(request: Request) -> Optional[str]:
    token = request.cookies.get(SESSION_COOKIE)
    return token if token and len(token) == 43 and token.isascii() else None


async def resolve_session_email(request: Request) -> Optional[str]:
    # Never accept pre-upgrade signed cookies or sessions absent from the store.
    token = _request_token(request)
    if not configured() or token is None:
        return None
    async with AsyncSessionLocal() as db:
        row = await db.get(BrowserSession, _token_hash(token))
        return row.email if row and row.expires_at > time.time() and _allowed(row.email) else None


def session_email(request: Request) -> Optional[str]:
    return getattr(request.state, "studio_session_email", None)


def _cookie_args(max_age: int) -> Dict[str, Any]:
    secure = settings.OAUTH_REDIRECT_URI.startswith("https://")
    return {"max_age": max_age, "httponly": True, "samesite": "lax", "secure": secure, "path": "/"}


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=settings.REQUEST_TIMEOUT_SECONDS)


def _page(message: str = "", status: int = 200) -> HTMLResponse:
    if not configured():
        message, status = "Sign-in is not configured on the server. See the backend log.", 503
        action = ""
    else:
        action = '<a class="button" href="/api/auth/google">Sign in with Google</a>'
    note = f'<p role="alert">{html.escape(message)}</p>' if message else ""
    return HTMLResponse(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Sign in - Global Pulse Studio</title><style>
body{{margin:0;min-height:100vh;display:grid;place-items:center;background:#f4f6f8;color:#17212b;font:16px/1.5 "IBM Plex Sans",system-ui,sans-serif}}
main{{box-sizing:border-box;width:100%;max-width:26rem;padding:2.5rem 2rem;background:#fff;border:1px solid #dde3e9;border-radius:.5rem}} h1{{margin:0;font-size:1.5rem;line-height:1.2}} p{{margin:.75rem 0 0;color:#53606d;overflow-wrap:anywhere}} p[role=alert]{{color:#a5211a}}
.button{{display:inline-flex;align-items:center;min-height:44px;margin-top:1.5rem;padding:0 1.25rem;border-radius:.375rem;background:#0b5cad;color:#fff;font-weight:600;text-decoration:none}}
.button:hover{{background:#084785}} .button:focus-visible{{outline:2px solid #0b5cad;outline-offset:3px}}
</style></head><body><main><h1>Global Pulse Studio</h1><p>Turn news coverage into sourced documentary scripts.</p>{note}{action}</main></body></html>""",
        status_code=status, headers={"Cache-Control": "no-store"})


@router.get("/login")
async def login_page(request: Request):
    return RedirectResponse("/", status_code=302) if session_email(request) else _page()


@router.get("/google")
async def start_google():
    if not configured():
        return _page()
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    challenge = _b64(hashlib.sha256(verifier.encode()).digest())
    query = urlencode({
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": settings.OAUTH_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    })
    response = RedirectResponse(f"{AUTHORIZE_URL}?{query}", status_code=302)
    response.set_cookie(
        STATE_COOKIE, sign({"state": state, "nonce": nonce, "verifier": verifier}, STATE_SECONDS), **_cookie_args(STATE_SECONDS)
    )
    return response


def _denied(reason: str) -> HTTPException:
    return HTTPException(status_code=403, detail=f"Sign-in refused: {reason}.")


@router.get("/callback")
async def callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if not configured():
        return _page()
    try:
        email = await _identify(request, code, state, error)
    except HTTPException as exc:
        return _page(exc.detail, exc.status_code)

    seconds = int(settings.SESSION_HOURS * 3600)
    response = RedirectResponse("/", status_code=302)
    response.set_cookie(SESSION_COOKIE, await issue_session(email, seconds), **_cookie_args(seconds))
    response.delete_cookie(STATE_COOKIE, path="/")
    return response


async def _identify(request: Request, code: str, state: str, error: str) -> str:
    """The verified, allowed email behind a Google callback; HTTPException otherwise."""
    pending = unsign(request.cookies.get(STATE_COOKIE))
    if error:
        raise _denied(f"Google returned {error[:64]}")
    if not pending or not code or not hmac.compare_digest(state.encode(), pending["state"].encode()):
        raise _denied("login state is missing, expired or does not match; start again from the app")

    try:
        async with http_client() as client:
            res = await client.post(TOKEN_URL, data={
                "code": code,
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "redirect_uri": settings.OAUTH_REDIRECT_URI,
                "grant_type": "authorization_code",
                "code_verifier": pending["verifier"],
            })
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="Could not reach Google to finish sign-in; try again.")
    if res.status_code != 200:
        raise _denied("Google did not accept the authorization code")
    try:
        claims = json.loads(_unb64(res.json()["id_token"].split(".")[1]))
        expires = float(claims["exp"])
    except (KeyError, IndexError, ValueError, TypeError, AttributeError):
        raise _denied("Google returned no usable identity")

    email = str(claims.get("email", "")).lower()
    if claims.get("iss") not in ISSUERS or claims.get("aud") != settings.GOOGLE_CLIENT_ID:
        raise _denied("identity token was not issued for this app")
    if expires < time.time() or not hmac.compare_digest(str(claims.get("nonce", "")).encode(), pending["nonce"].encode()):
        raise _denied("identity token is expired or replayed")
    if claims.get("email_verified") is not True:
        raise _denied("Google account email is not verified")
    if not _allowed(email):
        raise _denied(f"{email} is not on the allowed list")
    return email


@router.get("/me")
async def me(request: Request):
    email = session_email(request)
    return {"email": email, "is_admin": is_admin(email)}


@router.get("/logout")
async def logout(request: Request):
    token = _request_token(request)
    if token is not None:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(BrowserSession).where(BrowserSession.token_hash == _token_hash(token)))
            await db.commit()
    response = RedirectResponse("/api/auth/login", status_code=302)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response
