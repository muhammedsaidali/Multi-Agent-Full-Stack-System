"""Phase 10 independently loadable conversation-memory settings."""

import pytest

from packages.config import ConfigurationError, load_conversation_memory_settings


def test_memory_settings_load_without_model_or_storage_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OLLAMA_TEXT_MODEL", raising=False)
    monkeypatch.delenv("STORAGE_ACCESS_KEY", raising=False)
    monkeypatch.delenv("CONVERSATION_MEMORY_TOKEN_BUDGET", raising=False)

    settings = load_conversation_memory_settings(env_file=None)

    assert settings.conversation_memory_token_budget == 2048
    assert settings.conversation_memory_recent_messages == 6
    assert settings.conversation_summary_token_budget == 512


@pytest.mark.parametrize(
    ("memory_budget", "summary_budget"),
    (("127", "32"), ("2048", "2048"), ("2048", "4097")),
)
def test_memory_budgets_are_bounded_and_leave_recent_context_space(
    monkeypatch: pytest.MonkeyPatch,
    memory_budget: str,
    summary_budget: str,
) -> None:
    monkeypatch.setenv("CONVERSATION_MEMORY_TOKEN_BUDGET", memory_budget)
    monkeypatch.setenv("CONVERSATION_SUMMARY_TOKEN_BUDGET", summary_budget)

    with pytest.raises(ConfigurationError, match="CONVERSATION"):
        load_conversation_memory_settings(env_file=None)
