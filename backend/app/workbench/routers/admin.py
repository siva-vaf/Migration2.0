"""Admin API: the model catalog (master list of providers' models that users choose from).

Not used by the UI. Every request needs the ``X-Admin-Token`` header equal to ``ADMIN_API_TOKEN``
from backend/.env; without that setting the admin API answers 404. Example::

    curl -X POST http://localhost:8020/api/admin/model-catalog \
         -H "X-Admin-Token: $ADMIN_API_TOKEN" -H "Content-Type: application/json" \
         -d '{"provider": "openai", "model": "gpt-4.1", "label": "GPT-4.1", "description": "General purpose"}'
"""

from __future__ import annotations

import hmac
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import ModelCatalogEntry
from app.workbench import model_vault
from app.workbench.context import Workbench, get_session, get_workbench
from app.workbench.schemas import CatalogModelIn, CatalogModelOut, CatalogModelPatch


def require_admin(wb: Workbench = Depends(get_workbench),
                  x_admin_token: str | None = Header(default=None)) -> None:
    expected = wb.settings.admin_api_token
    if not expected:
        raise HTTPException(404, "not found")  # admin API switched off
    if not x_admin_token or not hmac.compare_digest(x_admin_token.encode(), expected.encode()):
        raise HTTPException(401, "a valid X-Admin-Token header is required")


router = APIRouter(prefix="/api/admin/model-catalog", tags=["admin"], dependencies=[Depends(require_admin)])


def _entry(session: Session, entry_id: uuid.UUID) -> ModelCatalogEntry:
    entry = session.get(ModelCatalogEntry, entry_id)
    if entry is None:
        raise HTTPException(404, "catalog entry not found")
    return entry


@router.get("", response_model=list[CatalogModelOut])
def list_catalog(session: Session = Depends(get_session)) -> list[CatalogModelOut]:
    """Every entry, including retired (inactive) ones."""
    return [CatalogModelOut.model_validate(m) for m in model_vault.catalog(session, include_inactive=True)]


@router.post("", response_model=CatalogModelOut, status_code=201)
def add_to_catalog(body: CatalogModelIn, session: Session = Depends(get_session)) -> CatalogModelOut:
    entry = ModelCatalogEntry(**body.model_dump())
    session.add(entry)
    try:
        session.flush()
    except IntegrityError:
        raise HTTPException(409, f"{body.provider} model {body.model} is already in the catalog") from None
    session.refresh(entry)
    return CatalogModelOut.model_validate(entry)


@router.patch("/{entry_id}", response_model=CatalogModelOut)
def change_catalog_entry(entry_id: uuid.UUID, body: CatalogModelPatch,
                         session: Session = Depends(get_session)) -> CatalogModelOut:
    """Rename, reorder, or retire (``is_active: false``) an entry. Retired entries are hidden from
    users; models they already added keep working."""
    entry = _entry(session, entry_id)
    for field, value in body.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(entry, field, value)
    session.flush()
    session.refresh(entry)
    return CatalogModelOut.model_validate(entry)


@router.delete("/{entry_id}", status_code=204)
def remove_from_catalog(entry_id: uuid.UUID, session: Session = Depends(get_session)) -> None:
    """Delete an entry for good. Models users already added keep working (they store the model id)."""
    session.delete(_entry(session, entry_id))
