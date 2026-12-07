"""GitHub as a project source: the OAuth connection, the user's repositories and branches, and the code download.

Connecting asks GitHub for the ``repo`` scope (read access to private repositories needs it; OAuth apps have
no read-only variant). The token is stored Fernet-encrypted in ``identity.github_connections`` and used only
from the backend; it never reaches the browser.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from app.config import Settings

API = "https://api.github.com"
AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
TOKEN_URL = "https://github.com/login/oauth/access_token"
CONNECT_SCOPES = "repo read:user user:email"
_REPO = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")
_MAX_REPO_PAGES = 10  # 1000 repositories
_MAX_BRANCH_PAGES = 10

# Tests replace this with an httpx.MockTransport.
transport: httpx.BaseTransport | None = None


class GitHubError(Exception):
    """GitHub refused or failed; the message is safe to show."""

    def __init__(self, message: str, status: int = 502) -> None:
        super().__init__(message)
        self.status = status


class GitHubAuthError(GitHubError):
    """The stored token no longer works (revoked or expired): the user must connect again."""

    def __init__(self) -> None:
        super().__init__("GitHub access was revoked or has expired; connect GitHub again", 409)


@dataclass(frozen=True)
class Profile:
    id: int
    login: str
    name: str
    email: str
    avatar_url: str | None


def _client(token: str | None = None, timeout: float = 20) -> httpx.Client:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
               "User-Agent": "stackshift-ai"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx.Client(base_url=API, headers=headers, timeout=timeout, follow_redirects=True, transport=transport)


def _check(response: httpx.Response, not_found: str = "not found on GitHub") -> httpx.Response:
    if response.status_code == 401:
        raise GitHubAuthError()
    if response.status_code == 404:
        raise GitHubError(not_found, 404)
    if response.status_code in (403, 429) and response.headers.get("x-ratelimit-remaining") == "0":
        raise GitHubError("GitHub's rate limit was reached; try again in a few minutes", 429)
    if response.status_code >= 400:
        raise GitHubError(f"GitHub answered {response.status_code}")
    return response


def valid_repo(full_name: str) -> bool:
    return bool(_REPO.match(full_name)) and ".." not in full_name


def exchange_code(settings: Settings, code: str, redirect_uri: str) -> tuple[str, str]:
    """The access token and granted scopes for an OAuth ``code``."""
    with httpx.Client(timeout=15, transport=transport) as client:
        body = client.post(TOKEN_URL, headers={"Accept": "application/json"}, data={
            "client_id": settings.github_client_id, "client_secret": settings.github_client_secret,
            "code": code, "redirect_uri": redirect_uri}).json()
    token = body.get("access_token")
    if not token:
        raise GitHubError("GitHub did not return an access token")
    return token, body.get("scope", "")


def profile(token: str) -> Profile:
    with _client(token) as client:
        user = _check(client.get("/user")).json()
        email = user.get("email") or ""
        if not email:
            emails = client.get("/user/emails")
            if emails.status_code == 200:
                verified = [e for e in emails.json() if e.get("verified")]
                primary = [e for e in verified if e.get("primary")]
                email = (primary or verified or [{}])[0].get("email", "")
    return Profile(id=int(user["id"]), login=user.get("login", ""), name=user.get("name") or "",
                   email=email, avatar_url=user.get("avatar_url"))


def _pages(client: httpx.Client, path: str, params: dict, max_pages: int, not_found: str) -> list[dict]:
    items: list[dict] = []
    for page in range(1, max_pages + 1):
        batch = _check(client.get(path, params={**params, "per_page": 100, "page": page}), not_found).json()
        items.extend(batch)
        if len(batch) < 100:
            break
    return items


def repositories(token: str) -> list[dict]:
    """Repositories the user owns, collaborates on or reaches through an organization, newest activity first."""
    with _client(token) as client:
        rows = _pages(client, "/user/repos", {"sort": "pushed", "affiliation": "owner,collaborator,organization_member"},
                      _MAX_REPO_PAGES, "repositories not found")
    return [{"full_name": r["full_name"], "name": r["name"], "owner": r["owner"]["login"],
             "description": r.get("description") or "", "private": bool(r.get("private")),
             "default_branch": r.get("default_branch") or "main", "language": r.get("language"),
             "pushed_at": r.get("pushed_at"), "archived": bool(r.get("archived"))} for r in rows]


def branches(token: str, full_name: str) -> list[str]:
    with _client(token) as client:
        rows = _pages(client, f"/repos/{full_name}/branches", {}, _MAX_BRANCH_PAGES,
                      "repository not found, or this account cannot read it")
    return [r["name"] for r in rows]


def resolve_commit(token: str, full_name: str, branch: str) -> str:
    """The commit the branch points at now, so the download and the record name the same code."""
    with _client(token) as client:
        body = _check(client.get(f"/repos/{full_name}/commits/{quote(branch, safe='')}",
                                 headers={"Accept": "application/vnd.github.sha"}),
                      f'branch "{branch}" not found in {full_name}')
    sha = body.text.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise GitHubError("GitHub did not return the branch's commit")
    return sha


def download_zip(token: str, full_name: str, commit: str, limit_bytes: int) -> bytes:
    """The repository at ``commit`` as a ZIP (one top-level folder), refusing anything over ``limit_bytes``."""
    with _client(token, timeout=300) as client, client.stream("GET", f"/repos/{full_name}/zipball/{commit}") as resp:
        _check(resp, "repository not found, or this account cannot read it")
        data = bytearray()
        for chunk in resp.iter_bytes():
            data += chunk
            if len(data) > limit_bytes:
                raise GitHubError(f"the repository is larger than the {limit_bytes // (1024 * 1024)} MB limit", 413)
    return bytes(data)


def revoke(settings: Settings, token: str) -> None:
    """Best effort: tell GitHub to drop the token when the user disconnects."""
    try:
        with httpx.Client(timeout=10, transport=transport) as client:
            client.request("DELETE", f"{API}/applications/{settings.github_client_id}/token",
                           auth=(settings.github_client_id, settings.github_client_secret),
                           json={"access_token": token}, headers={"Accept": "application/vnd.github+json"})
    except httpx.HTTPError:
        pass
