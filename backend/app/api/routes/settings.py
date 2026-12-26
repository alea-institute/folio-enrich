from __future__ import annotations

import logging

from fastapi import APIRouter, Header, HTTPException
from folio_propositions import WORKING_TAXONOMY
from pydantic import BaseModel

from app.api.auth import require_admin_fail_closed
from app.config import settings
from app.models.llm_models import (
    ConnectionTestRequest,
    ConnectionTestResponse,
    LLMProviderType,
    ModelInfo,
    ModelListRequest,
)
from app.services.llm.registry import (
    DEFAULT_MODELS,
    KNOWN_MODELS,
    PROVIDER_DISPLAY_NAMES,
    REQUIRES_API_KEY,
    get_provider,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings", tags=["settings"])

# Map of provider type → settings attribute name for API keys
_API_KEY_ATTRS: dict[LLMProviderType, str] = {
    LLMProviderType.openai: "openai_api_key",
    LLMProviderType.anthropic: "anthropic_api_key",
    LLMProviderType.google: "google_api_key",
    LLMProviderType.mistral: "mistral_api_key",
    LLMProviderType.cohere: "cohere_api_key",
    LLMProviderType.meta_llama: "meta_llama_api_key",
    LLMProviderType.groq: "groq_api_key",
    LLMProviderType.xai: "xai_api_key",
    LLMProviderType.github_models: "github_models_api_key",
}

# Settings attribute names for every API key (single source of truth, derived
# from the provider→attr map above). Used when persisting keys via PUT /settings.
_API_KEY_FIELDS: tuple[str, ...] = tuple(_API_KEY_ATTRS.values())


def _get_api_key_for_provider(
    provider_type: LLMProviderType,
    explicit_key: str | None = None,
) -> str | None:
    """Resolve the API key: explicit > stored in settings > None.

    When ``settings.require_user_api_key`` is enabled, the stored server key is
    NOT used as a fallback — only an explicit (request-supplied) key is honored.
    This keeps anonymous visitors on public deployments from spending the
    operator's key.
    """
    if explicit_key:
        return explicit_key
    if settings.require_user_api_key:
        return None
    attr = _API_KEY_ATTRS.get(provider_type)
    if attr:
        return getattr(settings, attr, None) or None
    return None


class SettingsUpdate(BaseModel):
    llm_provider: str | None = None
    llm_model: str | None = None
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    google_api_key: str | None = None
    mistral_api_key: str | None = None
    cohere_api_key: str | None = None
    meta_llama_api_key: str | None = None
    groq_api_key: str | None = None
    xai_api_key: str | None = None
    github_models_api_key: str | None = None
    # Per-task LLM overrides (empty string to clear, None to leave unchanged)
    llm_classifier_provider: str | None = None
    llm_classifier_model: str | None = None
    llm_extractor_provider: str | None = None
    llm_extractor_model: str | None = None
    llm_concept_provider: str | None = None
    llm_concept_model: str | None = None
    llm_branch_judge_provider: str | None = None
    llm_branch_judge_model: str | None = None
    llm_area_of_law_provider: str | None = None
    llm_area_of_law_model: str | None = None
    llm_synthetic_provider: str | None = None
    llm_synthetic_model: str | None = None
    llm_proposition_provider: str | None = None
    llm_proposition_model: str | None = None
    llm_individual_provider: str | None = None
    llm_individual_model: str | None = None
    llm_property_provider: str | None = None
    llm_property_model: str | None = None
    llm_document_type_provider: str | None = None
    llm_document_type_model: str | None = None
    # Ollama tier models
    ollama_auto_manage: bool | None = None
    ollama_model_simple: str | None = None
    ollama_model_medium: str | None = None
    ollama_model_complex: str | None = None
    # FOLIO OWL auto-update
    folio_auto_update: bool | None = None
    folio_update_check_interval_hours: int | None = None
    # Translation matching
    translation_matching_enabled: bool | None = None
    # Proposition annotation pre-selection
    proposition_extraction_enabled: bool | None = None
    # Post-job flow server defaults (used when an API caller sends nothing)
    post_job_review_default: bool | None = None
    post_job_push_default: bool | None = None


# Every task in orchestrator.LLM_TASKS (settings attrs use the task name, e.g.
# llm_property_provider — the property_llm rename applies only to TaskLLMs).
_TASK_LLM_FIELDS = (
    "classifier", "extractor", "concept", "branch_judge", "area_of_law", "synthetic",
    "individual", "property", "proposition", "document_type",
)


@router.get("")
async def get_settings() -> dict:
    # In bring-your-own-key mode the stored server keys are never used to serve
    # requests, so report them as unset — the UI then prompts for a user key
    # instead of showing "key saved".
    def _key_set(value: str) -> bool:
        return bool(value) and not settings.require_user_api_key

    result = {
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "require_user_api_key": settings.require_user_api_key,
        "openai_api_key_set": _key_set(settings.openai_api_key),
        "anthropic_api_key_set": _key_set(settings.anthropic_api_key),
        "google_api_key_set": _key_set(settings.google_api_key),
        "mistral_api_key_set": _key_set(settings.mistral_api_key),
        "cohere_api_key_set": _key_set(settings.cohere_api_key),
        "meta_llama_api_key_set": _key_set(settings.meta_llama_api_key),
        "groq_api_key_set": _key_set(settings.groq_api_key),
        "xai_api_key_set": _key_set(settings.xai_api_key),
        "github_models_api_key_set": _key_set(settings.github_models_api_key),
        "max_chunk_chars": settings.max_chunk_chars,
        "chunk_overlap_chars": settings.chunk_overlap_chars,
        "max_upload_size": settings.max_upload_size,
    }
    # Per-task LLM overrides
    task_overrides = {}
    for task in _TASK_LLM_FIELDS:
        provider = getattr(settings, f"llm_{task}_provider", "")
        model = getattr(settings, f"llm_{task}_model", "")
        if provider or model:
            task_overrides[task] = {"provider": provider, "model": model}
    result["task_llm_overrides"] = task_overrides
    # Ollama tier config
    result["ollama_auto_manage"] = settings.ollama_auto_manage
    result["ollama_model_simple"] = settings.ollama_model_simple
    result["ollama_model_medium"] = settings.ollama_model_medium
    result["ollama_model_complex"] = settings.ollama_model_complex
    # FOLIO OWL auto-update
    result["folio_auto_update"] = settings.folio_auto_update
    result["folio_update_check_interval_hours"] = settings.folio_update_check_interval_hours
    # Translation matching
    result["translation_matching_enabled"] = settings.translation_matching_enabled
    result["proposition_extraction_enabled"] = settings.proposition_extraction_enabled
    result["proposition_taxonomy"] = dict(WORKING_TAXONOMY)
    # Post-job flow: server defaults plus whether a push target exists. Only a
    # boolean is reported — never the insights URL or token.
    result["post_job_review_default"] = settings.post_job_review_default
    result["post_job_push_default"] = settings.post_job_push_default
    from app.services.insights_client import is_configured as insights_configured
    result["insights_configured"] = insights_configured()
    return result


@router.put("")
async def update_settings(
    update: SettingsUpdate,
    x_admin_token: str | None = Header(default=None),
) -> dict:
    # Every field here mutates the process-wide settings singleton, so a change
    # applies to every visitor's jobs: the default and per-task LLM routing (which
    # decides where document text is sent), Ollama tiers, FOLIO auto-update,
    # matching options, proposition extraction, the post-job defaults and stored
    # server keys. Any change needs admin: a public deploy fails closed without a
    # configured token, a local install without one stays open. Checked before
    # any assignment so a refused request changes nothing.
    if any(value is not None for value in update.model_dump().values()):
        require_admin_fail_closed(x_admin_token)
    # Every job needs both, and a blank one would make its AI stages stop or be skipped.
    for name, value in (("provider", update.llm_provider), ("model", update.llm_model)):
        if value is not None and not value.strip():
            raise HTTPException(
                status_code=422,
                detail=f"Choose a {name}, then save again. The saved settings did not change.",
            )
    if update.llm_provider is not None:
        settings.llm_provider = update.llm_provider
    if update.llm_model is not None:
        settings.llm_model = update.llm_model
    # Update any provided API keys — but NEVER persist a server-side key in
    # bring-your-own-key mode. On a public deployment the singleton settings are
    # shared across all visitors, so storing one user's key there is exactly the
    # leak BYOK exists to prevent. In BYOK mode keys are sent per-request only
    # (and persisted client-side in the browser); the server never holds one.
    if not settings.require_user_api_key:
        for fld in _API_KEY_FIELDS:
            val = getattr(update, fld, None)
            if val is not None:
                setattr(settings, fld, val)
    # Update per-task LLM overrides
    for task in _TASK_LLM_FIELDS:
        for suffix in ("provider", "model"):
            attr = f"llm_{task}_{suffix}"
            val = getattr(update, attr, None)
            if val is not None:
                setattr(settings, attr, val)
    # Update Ollama tier settings
    if update.ollama_auto_manage is not None:
        settings.ollama_auto_manage = update.ollama_auto_manage
    for tier in ("simple", "medium", "complex"):
        val = getattr(update, f"ollama_model_{tier}", None)
        if val is not None:
            setattr(settings, f"ollama_model_{tier}", val)
    # FOLIO OWL auto-update
    if update.folio_auto_update is not None:
        settings.folio_auto_update = update.folio_auto_update
    if update.folio_update_check_interval_hours is not None:
        settings.folio_update_check_interval_hours = update.folio_update_check_interval_hours
    # Translation matching — invalidate label caches when toggled
    if update.translation_matching_enabled is not None:
        old_val = settings.translation_matching_enabled
        settings.translation_matching_enabled = update.translation_matching_enabled
        if old_val != update.translation_matching_enabled:
            from app.services.folio.folio_service import FolioService
            svc = FolioService.get_instance()
            svc._labels_cache = None
            svc._labels_multi_cache = None
    if update.proposition_extraction_enabled is not None:
        settings.proposition_extraction_enabled = update.proposition_extraction_enabled
    if update.post_job_review_default is not None:
        settings.post_job_review_default = update.post_job_review_default
    if update.post_job_push_default is not None:
        settings.post_job_push_default = update.post_job_push_default
    return {"status": "ok", "message": "Settings updated"}


@router.get("/providers")
async def list_providers() -> dict:
    """Return provider metadata: display names, requires_api_key, default models."""
    providers = {}
    # Show the configured default provider first so it heads the dropdown (stable
    # sort keeps the remaining providers in their declared enum order).
    _ordered = sorted(LLMProviderType, key=lambda pt: pt.value != settings.llm_provider)
    for pt in _ordered:
        providers[pt.value] = {
            "display_name": PROVIDER_DISPLAY_NAMES.get(pt, pt.value),
            "requires_api_key": REQUIRES_API_KEY.get(pt, True),
            "default_model": DEFAULT_MODELS.get(pt, ""),
            "api_key_set": bool(
                _get_api_key_for_provider(pt)
            ),
        }
    return {
        "providers": providers,
        "current": {
            "provider": settings.llm_provider,
            "model": settings.llm_model,
        },
    }


@router.get("/known-models")
async def get_known_models() -> dict:
    """Return static fallback model lists (no API key needed)."""
    result = {}
    for pt, models in KNOWN_MODELS.items():
        result[pt.value] = [m.model_dump() for m in models]
    return {"models": result}


@router.post("/models")
async def list_models_dynamic(req: ModelListRequest) -> dict:
    """Dynamically list models from a provider's API."""
    api_key = _get_api_key_for_provider(req.provider, req.api_key)

    try:
        provider = get_provider(
            provider_type=req.provider,
            api_key=api_key,
            base_url=req.base_url,
        )
        models = await provider.list_models()
        return {
            "models": [m.model_dump() for m in models],
            "source": "dynamic",
        }
    except Exception as e:
        logger.debug("Dynamic model listing failed for %s: %s", req.provider, e)
        # Fall back to known models
        fallback = KNOWN_MODELS.get(req.provider, [])
        return {
            "models": [m.model_dump() for m in fallback],
            "source": "fallback",
            "error": str(e),
        }


@router.post("/test-connection")
async def test_connection(req: ConnectionTestRequest) -> ConnectionTestResponse:
    """Test an LLM provider connection."""
    api_key = _get_api_key_for_provider(req.provider, req.api_key)

    if REQUIRES_API_KEY.get(req.provider, True) and not api_key:
        return ConnectionTestResponse(
            success=False,
            message=f"No API key for {req.provider.value}",
        )

    try:
        provider = get_provider(
            provider_type=req.provider,
            api_key=api_key,
            base_url=req.base_url,
            model=req.model,
        )
        await provider.test_connection()
        return ConnectionTestResponse(
            success=True,
            message="Connection successful",
            model=req.model or provider.model,
        )
    except Exception as e:
        return ConnectionTestResponse(
            success=False,
            message=str(e),
        )


@router.get("/pricing")
async def get_pricing() -> dict:
    """Return LLM cost-per-document estimates from LiteLLM pricing DB."""
    from app.services.llm.pricing import fetch_pricing

    prices, fetched_at = await fetch_pricing()
    return {
        "prices": prices,
        "fetched_at": fetched_at,
        "model_count": len(prices),
    }
