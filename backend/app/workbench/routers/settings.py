"""Model configuration (primary / secondary slot, API keys stored encrypted) and UI preferences."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ModelConfiguration, User, UserPreference
from app.llm.base import LLMError
from app.security import redact, registry
from app.workbench.context import Workbench, current_user, get_session, get_workbench
from app.workbench.schemas import (
    ModelConfigIn,
    ModelConfigOut,
    ModelSlotsOut,
    ModelTestOut,
    PreferencesIO,
    Slot,
)
from app.workbench.security import mask_key

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _out(cfg: ModelConfiguration) -> ModelConfigOut:
    return ModelConfigOut(slot=cfg.slot, provider=cfg.provider, model=cfg.model,
                          api_key_hint=f"••••{cfg.api_key_last4}" if cfg.api_key_last4 else "••••",
                          verified_at=cfg.verified_at, updated_at=cfg.updated_at)


def model_slots(session: Session, user: User) -> dict[str, ModelConfiguration]:
    rows = session.scalars(select(ModelConfiguration).where(ModelConfiguration.user_id == user.id))
    return {row.slot: row for row in rows}


@router.get("/models", response_model=ModelSlotsOut)
def get_models(user: User = Depends(current_user), session: Session = Depends(get_session)) -> ModelSlotsOut:
    slots = model_slots(session, user)
    return ModelSlotsOut(**{s: _out(slots[s]) if s in slots else None for s in ("primary", "secondary")})


@router.put("/models/{slot}", response_model=ModelConfigOut)
def put_model(slot: Slot, body: ModelConfigIn, user: User = Depends(current_user),
              wb: Workbench = Depends(get_workbench), session: Session = Depends(get_session)) -> ModelConfigOut:
    cfg = model_slots(session, user).get(slot)
    key = (body.api_key or "").strip()
    if cfg is None and not key:
        raise HTTPException(400, "an API key is required")
    if cfg is None:
        cfg = ModelConfiguration(user_id=user.id, slot=slot)
        session.add(cfg)
    changed = cfg.model != body.model or cfg.provider != body.provider or bool(key)
    cfg.provider, cfg.model = body.provider, body.model
    if key:
        cfg.api_key_encrypted = wb.vault.encrypt(key)
        cfg.api_key_last4 = mask_key(key)
    if changed:
        cfg.verified_at = None
    session.flush()
    session.refresh(cfg)
    return _out(cfg)


@router.delete("/models/{slot}", status_code=204)
def delete_model(slot: Slot, user: User = Depends(current_user), session: Session = Depends(get_session)) -> None:
    cfg = model_slots(session, user).get(slot)
    if cfg is None:
        raise HTTPException(404, f"no {slot} model is configured")
    session.delete(cfg)


@router.post("/models/{slot}/test", response_model=ModelTestOut)
async def test_model(slot: Slot, user: User = Depends(current_user), wb: Workbench = Depends(get_workbench),
                     session: Session = Depends(get_session)) -> ModelTestOut:
    cfg = model_slots(session, user).get(slot)
    if cfg is None:
        raise HTTPException(404, f"no {slot} model is configured")
    key = wb.vault.decrypt(cfg.api_key_encrypted)
    registry.register(key)
    try:
        llm = wb.make_llm(cfg.model, key, wb.settings)
        await run_in_threadpool(llm.validate_credentials)
        cfg.verified_at = datetime.now(timezone.utc)
        return ModelTestOut(ok=True, message=f"{cfg.model} answered with this key")
    except LLMError as exc:
        return ModelTestOut(ok=False, message=redact(str(exc), key)[:500])
    finally:
        registry.unregister(key)
        del key


@router.get("/preferences", response_model=PreferencesIO)
def get_preferences(user: User = Depends(current_user), session: Session = Depends(get_session)) -> PreferencesIO:
    pref = session.get(UserPreference, user.id)
    return PreferencesIO.model_validate(pref) if pref else PreferencesIO()


@router.put("/preferences", response_model=PreferencesIO)
def put_preferences(body: PreferencesIO, user: User = Depends(current_user), wb: Workbench = Depends(get_workbench),
                    session: Session = Depends(get_session)) -> PreferencesIO:
    if body.default_max_repair_iterations > wb.settings.max_repair_iterations_cap:
        raise HTTPException(422, f"repair iterations cannot exceed {wb.settings.max_repair_iterations_cap}")
    pref = session.get(UserPreference, user.id)
    if pref is None:
        pref = UserPreference(user_id=user.id)
        session.add(pref)
    for field, value in body.model_dump().items():
        setattr(pref, field, value)
    return body
