"""The signed-in user's GitHub connection, used to import a repository as a project's code.

Connecting is an OAuth round trip: ``POST /api/github/connect`` returns GitHub's authorize URL, GitHub sends
the user back to ``/api/auth/github/callback`` (the app's one registered callback), which stores the token
and returns the browser to the page it came from.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.models import GitHubConnection, User
from app.workbench import github
from app.workbench.context import Workbench, current_user, get_session, get_workbench

router = APIRouter(prefix="/api/github", tags=["github"])
CONNECT_AUDIENCE = "github-connect"


class GitHubStatusOut(BaseModel):
    enabled: bool = Field(description="GitHub OAuth is configured on this server.")
    connected: bool
    login: str | None = None
    name: str | None = None
    email: str | None = None
    avatar_url: str | None = None
    can_read_private: bool = False


class ConnectIn(BaseModel):
    return_to: str = Field(default="/projects/new", max_length=300)


class ConnectOut(BaseModel):
    url: str


class RepositoryOut(BaseModel):
    full_name: str
    name: str
    owner: str
    description: str
    private: bool
    default_branch: str
    language: str | None
    pushed_at: datetime | None
    archived: bool


class BranchesOut(BaseModel):
    branches: list[str]


def require_enabled(wb: Workbench) -> None:
    if not wb.settings.github_enabled:
        raise HTTPException(404, "GitHub is not configured on this server")


def callback_url(wb: Workbench) -> str:
    return f"{wb.settings.public_api_url.rstrip('/')}/api/auth/github/callback"


def safe_return_path(path: str) -> str:
    """Only paths inside the app (no other site, no scheme)."""
    return path if path.startswith("/") and not path.startswith("//") and "\\" not in path else "/projects/new"


def token_of(session: Session, user: User, wb: Workbench) -> str:
    conn = session.get(GitHubConnection, user.id)
    if conn is None:
        raise HTTPException(409, "connect GitHub first")
    try:
        return wb.vault.decrypt(conn.token_encrypted)
    except ValueError:
        session.delete(conn)
        session.commit()
        raise HTTPException(409, "the stored GitHub access cannot be read any more; connect GitHub again") from None


def raise_for(exc: github.GitHubError, session: Session, user: User) -> None:
    """Turn a GitHub failure into an HTTP error; a dead token also ends the connection."""
    if isinstance(exc, github.GitHubAuthError):
        conn = session.get(GitHubConnection, user.id)
        if conn is not None:
            session.delete(conn)
            session.commit()
    raise HTTPException(exc.status, str(exc)) from None


@router.get("/status", response_model=GitHubStatusOut)
def status(user: User = Depends(current_user), wb: Workbench = Depends(get_workbench),
           session: Session = Depends(get_session)) -> GitHubStatusOut:
    conn = session.get(GitHubConnection, user.id) if wb.settings.github_enabled else None
    if conn is None:
        return GitHubStatusOut(enabled=wb.settings.github_enabled, connected=False)
    return GitHubStatusOut(enabled=True, connected=True, login=conn.login, name=conn.name, email=conn.email,
                           avatar_url=conn.avatar_url, can_read_private="repo" in conn.scopes.replace(",", " ").split())


@router.post("/connect", response_model=ConnectOut)
def connect(body: ConnectIn, user: User = Depends(current_user), wb: Workbench = Depends(get_workbench)) -> ConnectOut:
    require_enabled(wb)
    state = jwt.encode({"aud": CONNECT_AUDIENCE, "sub": str(user.id), "nonce": secrets.token_urlsafe(16),
                        "return_to": safe_return_path(body.return_to),
                        "exp": datetime.now(timezone.utc) + timedelta(minutes=10)},
                       wb.settings.jwt_secret, algorithm="HS256")
    query = urlencode({"client_id": wb.settings.github_client_id, "redirect_uri": callback_url(wb),
                       "scope": github.CONNECT_SCOPES, "state": state, "allow_signup": "false"})
    return ConnectOut(url=f"{github.AUTHORIZE_URL}?{query}")


def finish_connect(wb: Workbench, session: Session, claims: dict, code: str) -> str:
    """Store the connection for the user named in the state; returns where the browser goes next."""
    back = safe_return_path(str(claims.get("return_to", "")))
    sep = "&" if "?" in back else "?"
    user = session.get(User, uuid.UUID(claims["sub"]))
    if user is None or not user.is_active:
        return f"{back}{sep}{urlencode({'github_error': 'your account is not available'})}"
    try:
        token, scopes = github.exchange_code(wb.settings, code, callback_url(wb))
        who = github.profile(token)
    except (github.GitHubError, KeyError, ValueError):
        return f"{back}{sep}{urlencode({'github_error': 'GitHub did not complete the connection; try again'})}"
    except Exception:  # noqa: BLE001  network errors
        return f"{back}{sep}{urlencode({'github_error': 'GitHub could not be reached; try again'})}"
    store_connection(wb, session, user, token, scopes, who)
    return f"{back}{sep}github=connected"


def store_connection(wb: Workbench, session: Session, user: User, token: str, scopes: str,
                     who: github.Profile) -> None:
    """Keep the user's GitHub token (encrypted) for listing and importing repositories.
    Used by "Connect GitHub" and by GitHub sign-in, which asks for the same access."""
    conn = session.get(GitHubConnection, user.id) or GitHubConnection(user_id=user.id)
    conn.github_id, conn.login, conn.name, conn.email = who.id, who.login, who.name, who.email
    conn.avatar_url, conn.scopes = who.avatar_url, scopes[:300]
    conn.token_encrypted = wb.vault.encrypt(token)
    conn.connected_at = datetime.now(timezone.utc)
    session.merge(conn)


@router.delete("/connection", status_code=204)
def disconnect(user: User = Depends(current_user), wb: Workbench = Depends(get_workbench),
               session: Session = Depends(get_session)) -> None:
    conn = session.get(GitHubConnection, user.id)
    if conn is None:
        return
    try:
        token = wb.vault.decrypt(conn.token_encrypted)
    except ValueError:
        token = ""
    session.delete(conn)
    if token and wb.settings.github_enabled:
        github.revoke(wb.settings, token)


@router.get("/repos", response_model=list[RepositoryOut])
async def repositories(user: User = Depends(current_user), wb: Workbench = Depends(get_workbench),
                       session: Session = Depends(get_session)) -> list[RepositoryOut]:
    require_enabled(wb)
    token = token_of(session, user, wb)
    try:
        rows = await run_in_threadpool(github.repositories, token)
    except github.GitHubError as exc:
        raise_for(exc, session, user)
    return [RepositoryOut(**r) for r in rows]


@router.get("/repos/{owner}/{repo}/branches", response_model=BranchesOut)
async def repository_branches(owner: str, repo: str, user: User = Depends(current_user),
                              wb: Workbench = Depends(get_workbench),
                              session: Session = Depends(get_session)) -> BranchesOut:
    require_enabled(wb)
    full_name = f"{owner}/{repo}"
    if not github.valid_repo(full_name):
        raise HTTPException(422, "not a repository name")
    token = token_of(session, user, wb)
    try:
        names = await run_in_threadpool(github.branches, token, full_name)
    except github.GitHubError as exc:
        raise_for(exc, session, user)
    return BranchesOut(branches=names)
