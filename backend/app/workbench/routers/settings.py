"""Model vault (any provider, keys stored encrypted), primary/fallback choice, and UI preferences."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import ModelConfiguration, User, UserPreference
from app.llm.base import LLMError
from app.llm.spec import ModelSpec
from app.security import redact, registry
from app.workbench import model_vault
from app.workbench.context import Workbench, current_user, get_session, get_workbench
from app.workbench.schemas import (
    CatalogModelOut,
    ModelIn,
    ModelOut,
    ModelRolesIn,
    ModelTestIn,
    ModelTestOut,
    ModelVaultOut,
    PreferencesIO,
    SelfHostedPreset,
)
from app.workbench.security import mask_key

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _out(cfg: ModelConfiguration, wb: Workbench, primary_id: uuid.UUID | None, fallback_id: uuid.UUID | None) -> ModelOut:
    role = "primary" if cfg.id == primary_id else "fallback" if cfg.id == fallback_id else None
    return ModelOut(id=cfg.id, name=cfg.name, location=cfg.location, provider=cfg.provider, model=cfg.model,
                    base_url=cfg.base_url, api_version=cfg.api_version,
                    api_key_hint=f"••••{cfg.api_key_last4}" if cfg.api_key_encrypted is not None else "",
                    uses_server_key=model_vault.uses_server_key(cfg, wb.settings), role=role,
                    verified_at=cfg.verified_at, updated_at=cfg.updated_at)


def _vault(session: Session, user: User, wb: Workbench) -> ModelVaultOut:
    roles = model_vault.roles(session, user)
    s = wb.settings
    preset = SelfHostedPreset(base_url=s.vllm_base_url, model=s.vllm_model, has_key=bool(s.vllm_api_key)) \
        if s.vllm_base_url else None
    return ModelVaultOut(models=[_out(c, wb, roles.primary_id, roles.fallback_id) for c in model_vault.entries(session, user)],
                         primary_id=roles.primary_id, fallback_id=roles.fallback_id, self_hosted_preset=preset)


def _entry(session: Session, user: User, model_id: uuid.UUID) -> ModelConfiguration:
    cfg = session.get(ModelConfiguration, model_id)
    if cfg is None or cfg.user_id != user.id:
        raise HTTPException(404, "model not found")
    return cfg


def _apply(session: Session, cfg: ModelConfiguration, body: ModelIn, wb: Workbench) -> None:
    model_vault.require_listed(session, body.provider, body.model, cfg if cfg.id else None)
    key = (body.api_key or "").strip()
    base_url, api_version = model_vault.normalize(body.provider, body.location, body.base_url, body.api_version, key,
                                                  cfg.api_key_encrypted is not None and cfg.provider == body.provider)
    changed = (cfg.provider, cfg.model, cfg.base_url, cfg.api_version) != (body.provider, body.model, base_url, api_version)
    if cfg.provider != body.provider and not key:
        cfg.api_key_encrypted, cfg.api_key_last4 = None, ""  # a key belongs to one provider
    cfg.name, cfg.location, cfg.provider, cfg.model = body.name, body.location, body.provider, body.model
    cfg.base_url, cfg.api_version = base_url, api_version
    if key:
        cfg.api_key_encrypted, cfg.api_key_last4 = wb.vault.encrypt(key), mask_key(key)
    if changed or key:
        cfg.verified_at = None


def _flush(session: Session) -> None:
    try:
        session.flush()
    except IntegrityError:
        raise HTTPException(409, "you already have a model with this name") from None


async def _check(spec: ModelSpec, wb: Workbench) -> ModelTestOut:
    if spec.api_key:
        registry.register(spec.api_key)
    try:
        llm = wb.make_llm(spec, wb.settings)
        await run_in_threadpool(llm.validate_credentials)
        return ModelTestOut(ok=True, message=f"{spec.model} answered.")
    except LLMError as exc:
        return ModelTestOut(ok=False, message=redact(str(exc), spec.api_key)[:500] if spec.api_key else str(exc)[:500])
    finally:
        if spec.api_key:
            registry.unregister(spec.api_key)


@router.get("/model-catalog", response_model=list[CatalogModelOut])
def model_catalog(user: User = Depends(current_user), session: Session = Depends(get_session)) -> list[CatalogModelOut]:
    """The models users can choose from (read-only; rows are added directly in settings.model_catalog)."""
    return [CatalogModelOut.model_validate(m) for m in model_vault.catalog(session)]


@router.get("/models", response_model=ModelVaultOut)
def get_models(user: User = Depends(current_user), wb: Workbench = Depends(get_workbench),
               session: Session = Depends(get_session)) -> ModelVaultOut:
    return _vault(session, user, wb)


@router.post("/models", response_model=ModelOut, status_code=201)
def add_model(body: ModelIn, user: User = Depends(current_user), wb: Workbench = Depends(get_workbench),
              session: Session = Depends(get_session)) -> ModelOut:
    cfg = ModelConfiguration(user_id=user.id)
    _apply(session, cfg, body, wb)
    session.add(cfg)
    _flush(session)
    roles = model_vault.roles(session, user)
    if roles.primary_id is None:  # the first model becomes the primary
        roles.primary_id = cfg.id
    session.flush()
    session.refresh(cfg)
    return _out(cfg, wb, roles.primary_id, roles.fallback_id)


@router.put("/models/{model_id}", response_model=ModelOut)
def update_model(model_id: uuid.UUID, body: ModelIn, user: User = Depends(current_user),
                 wb: Workbench = Depends(get_workbench), session: Session = Depends(get_session)) -> ModelOut:
    cfg = _entry(session, user, model_id)
    _apply(session, cfg, body, wb)
    _flush(session)
    session.refresh(cfg)
    roles = model_vault.roles(session, user)
    return _out(cfg, wb, roles.primary_id, roles.fallback_id)


@router.delete("/models/{model_id}", status_code=204)
def delete_model(model_id: uuid.UUID, user: User = Depends(current_user),
                 session: Session = Depends(get_session)) -> None:
    cfg = _entry(session, user, model_id)
    roles = model_vault.roles(session, user)
    if roles.fallback_id == cfg.id:
        roles.fallback_id = None
    if roles.primary_id == cfg.id:
        # Runs always need a primary: the fallback, if there is one, takes its place.
        roles.primary_id, roles.fallback_id = roles.fallback_id, None
    session.delete(cfg)


@router.put("/models-roles", response_model=ModelVaultOut)
def set_roles(body: ModelRolesIn, user: User = Depends(current_user), wb: Workbench = Depends(get_workbench),
              session: Session = Depends(get_session)) -> ModelVaultOut:
    own = {c.id for c in model_vault.entries(session, user)}
    for value in (body.primary_id, body.fallback_id):
        if value is not None and value not in own:
            raise HTTPException(404, "model not found")
    if body.fallback_id is not None and body.fallback_id == body.primary_id:
        raise HTTPException(422, "the fallback must be a different model than the primary")
    roles = model_vault.roles(session, user)
    roles.primary_id, roles.fallback_id = body.primary_id, body.fallback_id
    session.flush()
    return _vault(session, user, wb)


@router.post("/models/{model_id}/test", response_model=ModelTestOut)
async def test_model(model_id: uuid.UUID, user: User = Depends(current_user), wb: Workbench = Depends(get_workbench),
                     session: Session = Depends(get_session)) -> ModelTestOut:
    cfg = _entry(session, user, model_id)
    result = await _check(model_vault.spec_of(cfg, wb.vault, wb.settings), wb)
    if result.ok:
        cfg.verified_at = datetime.now(timezone.utc)
    return result


@router.post("/models-test", response_model=ModelTestOut)
async def test_draft(body: ModelTestIn, user: User = Depends(current_user), wb: Workbench = Depends(get_workbench),
                     session: Session = Depends(get_session)) -> ModelTestOut:
    """Test a model before it is saved (Test connection in the add / edit dialog)."""
    stored = _entry(session, user, body.id) if body.id else None
    model_vault.require_listed(session, body.provider, body.model, stored)
    key = (body.api_key or "").strip()
    reuse = stored is not None and not key and stored.provider == body.provider
    base_url, api_version = model_vault.normalize(body.provider, body.location, body.base_url, body.api_version, key,
                                                  reuse and stored.api_key_encrypted is not None)
    draft = ModelConfiguration(provider=body.provider, model=body.model, base_url=base_url, api_version=api_version,
                               api_key_encrypted=stored.api_key_encrypted if reuse else None)
    spec = model_vault.spec_of(draft, wb.vault, wb.settings)
    if key:
        spec = ModelSpec(spec.provider, spec.model, key, spec.base_url, spec.api_version)
    return await _check(spec, wb)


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
