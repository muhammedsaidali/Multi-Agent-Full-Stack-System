"""Phase 11 independently loadable bounded graph settings."""

import pytest

from packages.config import ConfigurationError, load_agent_graph_settings


def test_agent_graph_settings_load_without_unrelated_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OLLAMA_TEXT_MODEL", raising=False)
    monkeypatch.delenv("STORAGE_ACCESS_KEY", raising=False)
    monkeypatch.delenv("AGENT_GRAPH_MAX_TOOL_CALLS", raising=False)

    settings = load_agent_graph_settings(env_file=None)

    assert settings.agent_graph_max_retrieval_attempts == 2
    assert settings.agent_graph_max_synthesis_revisions == 1
    assert settings.agent_graph_max_subqueries == 5
    assert settings.agent_graph_max_tool_calls == 12
    assert settings.agent_graph_timeout_seconds == 120


@pytest.mark.parametrize(
    ("name", "value"),
    (
        ("AGENT_GRAPH_MAX_RETRIEVAL_ATTEMPTS", "3"),
        ("AGENT_GRAPH_MAX_SYNTHESIS_REVISIONS", "2"),
        ("AGENT_GRAPH_MAX_SUBQUERIES", "6"),
        ("AGENT_GRAPH_MAX_TOOL_CALLS", "13"),
        ("AGENT_GRAPH_TIMEOUT_SECONDS", "0"),
    ),
)
def test_agent_graph_hard_limits_cannot_exceed_the_project_plan(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: str,
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ConfigurationError, match="AGENT_GRAPH"):
        load_agent_graph_settings(env_file=None)
