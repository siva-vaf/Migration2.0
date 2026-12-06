"""Everything the workbench API needs, built once per app and stored on ``app.state.workbench``."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import User
from app.db.session import Database
from app.graph.state import ExecutorFactory
from app.jobs.runner import JobRunner
from app.llm.base import LLMClient
from app.llm.spec import ModelSpec
from app.workbench.security import KeyVault, TokenService
from app.workbench.store import DbMirroredJobStore

LLMFactory = Callable[[ModelSpec, Settings], LLMClient]


@dataclass
class Workbench:
    settings: Settings
    db: Database
    tokens: TokenService
    vault: KeyVault
    store: DbMirroredJobStore
    runner: JobRunner
    make_llm: LLMFactory
    make_executor: ExecutorFactory


def get_workbench(request: Request) -> Workbench:
    wb = getattr(request.app.state, "workbench", None)
    if wb is None:
        raise HTTPException(503, "the workbench database is not configured")
    return wb


def get_session(wb: Workbench = Depends(get_workbench)) -> Iterator[Session]:
    with wb.db.session() as session:
        yield session


_bearer = HTTPBearer(auto_error=False)


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    wb: Workbench = Depends(get_workbench),
    session: Session = Depends(get_session),
) -> User:
    user_id = wb.tokens.verify(credentials.credentials) if credentials else None
    user = session.get(User, user_id) if user_id else None
    if user is None or not user.is_active:
        raise HTTPException(401, "not signed in", headers={"WWW-Authenticate": "Bearer"})
    return user
