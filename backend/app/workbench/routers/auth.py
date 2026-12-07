"""Sign-up, sign-in (email + password or GitHub OAuth) and the signed-in user's profile."""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import User, UserPreference
from app.workbench.context import Workbench, current_user, get_session, get_workbench
from app.workbench import github
from app.workbench.routers import github as github_routes
from app.workbench.schemas import (
    LoginIn,
    PasswordChangeIn,
    ProfileIn,
    ProvidersOut,
    RegisterIn,
    TokenOut,
    UserOut,
)
from app.workbench.security import hash_password, verify_password

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])

GITHUB_AUTHORIZE = github.AUTHORIZE_URL
_STATE_AUDIENCE = "github-oauth-state"


def user_out(user: User) -> UserOut:
    out = UserOut.model_validate(user)
    out.has_password = bool(user.password_hash)
    return out


def _by_email(session: Session, email: str) -> User | None:
    return session.scalar(select(User).where(func.lower(User.email) == email.lower()))


def _signed_in(wb: Workbench, user: User) -> TokenOut:
    user.last_login_at = datetime.now(timezone.utc)
    token, expires = wb.tokens.issue(user.id)
    return TokenOut(access_token=token, expires_at=expires, user=user_out(user))


@router.get("/providers", response_model=ProvidersOut)
def providers(wb: Workbench = Depends(get_workbench)) -> ProvidersOut:
    return ProvidersOut(github=wb.settings.github_enabled)


@router.post("/register", response_model=TokenOut, status_code=201)
def register(body: RegisterIn, wb: Workbench = Depends(get_workbench),
             session: Session = Depends(get_session)) -> TokenOut:
    if _by_email(session, body.email):
        raise HTTPException(409, "an account with this email already exists")
    user = User(email=body.email, full_name=body.full_name.strip(), password_hash=hash_password(body.password),
                auth_provider="password")
    session.add(user)
    session.flush()
    session.add(UserPreference(user_id=user.id))
    return _signed_in(wb, user)


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, wb: Workbench = Depends(get_workbench), session: Session = Depends(get_session)) -> TokenOut:
    user = _by_email(session, body.email.strip())
    if user is None or not verify_password(body.password, user.password_hash) or not user.is_active:
        raise HTTPException(401, "email or password is incorrect")
    return _signed_in(wb, user)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)) -> UserOut:
    return user_out(user)


@router.patch("/me", response_model=UserOut)
def update_me(body: ProfileIn, user: User = Depends(current_user), session: Session = Depends(get_session)) -> UserOut:
    if body.email is not None and body.email.lower() != user.email.lower():
        other = _by_email(session, body.email)
        if other is not None:
            raise HTTPException(409, "another account already uses this email")
        user.email = body.email
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
    if body.role is not None:
        user.role = body.role.strip()
    session.merge(user)
    return user_out(user)


@router.post("/change-password", status_code=204)
def change_password(body: PasswordChangeIn, user: User = Depends(current_user),
                    session: Session = Depends(get_session)) -> None:
    # GitHub-only accounts have no password yet: they may set one without the current password.
    if user.password_hash and not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    session.merge(user)


# ------------------------------------------------------------------ GitHub OAuth
def _require_github(wb: Workbench) -> None:
    if not wb.settings.github_enabled:
        raise HTTPException(404, "GitHub sign-in is not configured on this server")


def _callback_url(wb: Workbench) -> str:
    return f"{wb.settings.public_api_url.rstrip('/')}/api/auth/github/callback"


def _frontend(wb: Workbench, fragment: dict[str, str]) -> RedirectResponse:
    # The token travels in the URL fragment, which browsers never send to a server.
    return RedirectResponse(f"{wb.settings.frontend_url.rstrip('/')}/auth/callback#{urlencode(fragment)}", 302)


@router.get("/github/login")
def github_login(wb: Workbench = Depends(get_workbench)) -> RedirectResponse:
    _require_github(wb)
    state = jwt.encode({"aud": _STATE_AUDIENCE, "nonce": secrets.token_urlsafe(16),
                        "exp": datetime.now(timezone.utc) + timedelta(minutes=10)},
                       wb.settings.jwt_secret, algorithm="HS256")
    query = urlencode({"client_id": wb.settings.github_client_id, "redirect_uri": _callback_url(wb),
                       # Also repository read access, so a GitHub sign-in lists the user's repositories
                       # in New project without a second "Connect GitHub" step.
                       "scope": github.CONNECT_SCOPES, "state": state, "allow_signup": "true"})
    return RedirectResponse(f"{GITHUB_AUTHORIZE}?{query}", 302)


@router.get("/github/callback")
def github_callback(code: str = "", state: str = "", error: str = "",
                    wb: Workbench = Depends(get_workbench), session: Session = Depends(get_session)) -> RedirectResponse:
    _require_github(wb)
    try:
        claims = jwt.decode(state, wb.settings.jwt_secret, algorithms=["HS256"],
                            audience=[_STATE_AUDIENCE, github_routes.CONNECT_AUDIENCE])
    except jwt.PyJWTError:
        claims = {}
    if claims.get("aud") == github_routes.CONNECT_AUDIENCE:  # connecting GitHub to import repositories
        if error or not code:
            back = github_routes.safe_return_path(str(claims.get("return_to", "")))
            sep = "&" if "?" in back else "?"
            return RedirectResponse(f"{wb.settings.frontend_url.rstrip('/')}{back}{sep}"
                                    f"{urlencode({'github_error': 'GitHub connection was cancelled'})}", 302)
        target = github_routes.finish_connect(wb, session, claims, code)
        return RedirectResponse(f"{wb.settings.frontend_url.rstrip('/')}{target}", 302)
    if error or not code:
        return _frontend(wb, {"error": error or "GitHub sign-in was cancelled"})
    if not claims:
        return _frontend(wb, {"error": "GitHub sign-in expired, please try again"})
    try:
        token, scopes = github.exchange_code(wb.settings, code, _callback_url(wb))
        who = github.profile(token)
    except (httpx.HTTPError, github.GitHubError, KeyError, ValueError) as exc:
        logger.warning("GitHub sign-in failed: %s", type(exc).__name__)
        return _frontend(wb, {"error": "GitHub sign-in failed"})
    github_id, email = who.id, who.email
    profile = {"name": who.name, "login": who.login, "avatar_url": who.avatar_url}
    user = session.scalar(select(User).where(User.github_id == github_id))
    if user is None and email:
        user = _by_email(session, email)  # link GitHub to an existing account with the same verified email
    if user is None:
        if not email:
            return _frontend(wb, {"error": "your GitHub account has no verified email address"})
        user = User(email=email, full_name=profile.get("name") or profile.get("login") or "", auth_provider="github")
        session.add(user)
        session.flush()
        session.add(UserPreference(user_id=user.id))
    if not user.is_active:
        return _frontend(wb, {"error": "this account is disabled"})
    user.github_id, user.github_login = github_id, profile.get("login")
    user.avatar_url = profile.get("avatar_url") or user.avatar_url
    github_routes.store_connection(wb, session, user, token, scopes, who)
    out = _signed_in(wb, user)
    return _frontend(wb, {"token": out.access_token})
