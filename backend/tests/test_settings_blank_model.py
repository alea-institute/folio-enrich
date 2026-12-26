"""PUT /settings refuses a blank provider or model and keeps what is saved."""

import pytest

from app.config import settings


@pytest.fixture(autouse=True)
def saved(monkeypatch):
    monkeypatch.setattr(settings, "require_user_api_key", False)
    monkeypatch.setattr(settings, "admin_token", "")
    monkeypatch.setattr(settings, "llm_provider", "openai")
    monkeypatch.setattr(settings, "llm_model", "gpt-4o")
    monkeypatch.setattr(settings, "translation_matching_enabled", True)
    monkeypatch.setattr(settings, "llm_concept_model", "old")


@pytest.mark.parametrize("blank", ["", "  \n"])
@pytest.mark.parametrize("name", ["provider", "model"])
async def test_a_blank_choice_is_refused_and_nothing_changes(client, name, blank):
    body = {"llm_provider": "google", "llm_model": "gemini-x", "translation_matching_enabled": False,
            f"llm_{name}": blank}
    reply = await client.put("/settings", json=body)
    assert reply.status_code == 422
    assert reply.json()["detail"] == f"Choose a {name}, then save again. The saved settings did not change."
    assert (settings.llm_provider, settings.llm_model, settings.translation_matching_enabled) == ("openai", "gpt-4o", True)


async def test_other_options_save_without_a_choice(client):
    assert (await client.put("/settings", json={"translation_matching_enabled": False})).status_code == 200
    assert (settings.llm_provider, settings.llm_model, settings.translation_matching_enabled) == ("openai", "gpt-4o", False)


async def test_a_blank_task_override_still_clears_it(client):
    assert (await client.put("/settings", json={"llm_concept_model": ""})).status_code == 200
    assert settings.llm_concept_model == ""


async def test_the_admin_check_still_comes_first(client, monkeypatch):
    monkeypatch.setattr(settings, "admin_token", "s3cret-admin")
    assert (await client.put("/settings", json={"llm_model": ""})).status_code == 403
