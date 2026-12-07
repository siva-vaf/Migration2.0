"""A user's model list ("vault") and which entries are the primary and the fallback model."""

from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import ModelCatalogEntry, ModelConfiguration, ModelRoles, User
from app.llm.openai_compat import api_base, check_base_url
from app.llm.spec import PROVIDERS, ModelSpec
from app.workbench.security import KeyVault


def catalog(session: Session, *, include_inactive: bool = False) -> list[ModelCatalogEntry]:
    """The master model list, in display order."""
    query = select(ModelCatalogEntry).order_by(ModelCatalogEntry.provider, ModelCatalogEntry.sort_order,
                                               ModelCatalogEntry.label)
    if not include_inactive:
        query = query.where(ModelCatalogEntry.is_active.is_(True))
    return list(session.scalars(query))


def require_listed(session: Session, provider: str, model: str, current: ModelConfiguration | None = None) -> None:
    """Users may only choose models from the catalog. An entry they already have stays valid while
    its provider and model do not change, even if the catalog entry was retired since."""
    if current is not None and (current.provider, current.model) == (provider, model):
        return
    listed = session.scalar(select(ModelCatalogEntry.id).where(
        ModelCatalogEntry.provider == provider, ModelCatalogEntry.model == model, ModelCatalogEntry.is_active.is_(True)))
    if listed is None:
        raise HTTPException(422, f'"{model}" is not in the model list for {PROVIDERS[provider]["label"]}; '
                                 "choose one of the listed models")


def add_preset_to_catalog(session: Session, settings: Settings) -> None:
    """The server's own model (VLLM_MODEL) is always in the list, so users can pick it."""
    model = settings.vllm_model.strip()
    if not settings.vllm_base_url or not model:
        return
    exists = session.scalar(select(ModelCatalogEntry.id).where(
        ModelCatalogEntry.provider == "openai_compatible", ModelCatalogEntry.model == model))
    if exists is None:
        session.add(ModelCatalogEntry(provider="openai_compatible", model=model, label=model,
                                      description="Served by this app's model server", sort_order=10))


def entries(session: Session, user: User) -> list[ModelConfiguration]:
    return list(session.scalars(select(ModelConfiguration).where(ModelConfiguration.user_id == user.id)
                                .order_by(ModelConfiguration.created_at)))


def roles(session: Session, user: User) -> ModelRoles:
    row = session.get(ModelRoles, user.id)
    if row is None:
        row = ModelRoles(user_id=user.id)
        session.add(row)
    return row


def _same_server(a: str, b: str) -> bool:
    spec = lambda url: ModelSpec("openai_compatible", "", base_url=url)  # noqa: E731
    return bool(a and b) and api_base(spec(a)).lower() == api_base(spec(b)).lower()


def uses_server_key(cfg: ModelConfiguration, settings: Settings) -> bool:
    """A self-hosted entry without its own key, on the server's preset URL, uses the preset key."""
    return (cfg.provider == "openai_compatible" and cfg.api_key_encrypted is None and bool(settings.vllm_api_key)
            and _same_server(cfg.base_url or "", settings.vllm_base_url))


def spec_of(cfg: ModelConfiguration, vault: KeyVault, settings: Settings) -> ModelSpec:
    """Everything needed to call this entry. Holds the decrypted key: keep it in memory only."""
    if cfg.api_key_encrypted is not None:
        key = vault.decrypt(cfg.api_key_encrypted)
    elif uses_server_key(cfg, settings):
        key = settings.vllm_api_key
    else:
        key = ""
    return ModelSpec(provider=cfg.provider, model=cfg.model, api_key=key, base_url=cfg.base_url or "",
                     api_version=cfg.api_version or "")


def normalize(provider: str, location: str, base_url: str | None, api_version: str | None,
              key: str, has_stored_key: bool) -> tuple[str | None, str | None]:
    """Check that the fields fit the provider; return the cleaned base URL and API version."""
    info = PROVIDERS[provider]
    if info["location"] != location:
        where = "your own server" if location == "self_hosted" else "a cloud provider"
        raise HTTPException(422, f"{info['label']} is not available as {where}")
    url = (base_url or "").strip()
    if info["needs_url"] and not url:
        raise HTTPException(422, "Azure OpenAI needs its endpoint URL" if provider == "azure_openai"
                            else "your own server needs its URL, e.g. http://192.168.0.100:8001/v1")
    if url:
        try:
            url = check_base_url(url)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
    if info["needs_key"] and not key and not has_stored_key:
        raise HTTPException(422, f"{info['label']} needs an API key")
    version = (api_version or "").strip() if provider == "azure_openai" else ""
    return url or None, version or None
