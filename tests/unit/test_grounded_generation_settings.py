"""Phase 09 independently loadable generation-limit settings."""

import pytest

from packages.config import ConfigurationError, load_grounded_generation_settings


def test_generation_settings_load_without_model_or_storage_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OLLAMA_TEXT_MODEL", raising=False)
    monkeypatch.delenv("STORAGE_ACCESS_KEY", raising=False)
    monkeypatch.delenv("GROUNDED_GENERATION_MAX_ATTEMPTS", raising=False)

    assert load_grounded_generation_settings(env_file=None).grounded_generation_max_attempts == 2


@pytest.mark.parametrize("value", ("0", "4"))
def test_generation_attempt_limit_is_bounded(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv("GROUNDED_GENERATION_MAX_ATTEMPTS", value)

    with pytest.raises(ConfigurationError, match="GROUNDED_GENERATION_MAX_ATTEMPTS"):
        load_grounded_generation_settings(env_file=None)
