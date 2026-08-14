"""Structural enforcement for the model-gateway phase gate."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_PROVIDER = ROOT / "packages" / "models" / "ollama_provider.py"
MODEL_CLIENT_MODULES = {"langchain_ollama", "ollama"}
FORBIDDEN_CONSTRUCTORS = {"ChatOllama", "OllamaEmbeddings"}


def _python_sources() -> list[Path]:
    return sorted((ROOT / "apps").rglob("*.py")) + sorted((ROOT / "packages").rglob("*.py"))


def _called_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


def test_only_ollama_provider_imports_model_client_sdks() -> None:
    """Application and shared modules cannot bypass the model provider."""

    violations: list[str] = []
    for path in _python_sources():
        if path == ALLOWED_PROVIDER:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported = {alias.name.split(".", 1)[0] for alias in node.names}
                if imported & MODEL_CLIENT_MODULES:
                    violations.append(str(path.relative_to(ROOT)))
            elif isinstance(node, ast.ImportFrom):
                module = (node.module or "").split(".", 1)[0]
                if module in MODEL_CLIENT_MODULES:
                    violations.append(str(path.relative_to(ROOT)))

    assert violations == []


def test_application_modules_do_not_construct_langchain_models() -> None:
    """The phase's explicitly forbidden constructors remain behind the gateway."""

    violations: list[str] = []
    for path in _python_sources():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _called_name(node) in FORBIDDEN_CONSTRUCTORS:
                violations.append(str(path.relative_to(ROOT)))

    assert violations == []
