from __future__ import annotations

import importlib.util
import json
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ProjectConfigurationTests(unittest.TestCase):
    def test_required_pytest_markers_are_registered(self) -> None:
        config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        markers = config["tool"]["pytest"]["ini_options"]["markers"]
        names = {marker.split(":", 1)[0] for marker in markers}
        self.assertEqual(
            names,
            {"unit", "integration", "e2e", "slow", "security", "evaluation"},
        )

    def test_runtime_and_development_install_files_are_separate(self) -> None:
        runtime = (ROOT / "requirements.txt").read_text(encoding="utf-8").strip()
        development = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").strip()
        self.assertEqual(runtime, "-e .")
        self.assertEqual(development, "-e .[dev]")

    def test_persistence_dependencies_are_declared_directly(self) -> None:
        config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        dependencies = config["project"]["dependencies"]
        self.assertTrue(any(value.startswith("sqlalchemy") for value in dependencies))
        self.assertTrue(any(value.startswith("alembic") for value in dependencies))
        self.assertTrue(any(value.startswith("psycopg[") for value in dependencies))

    def test_object_storage_dependency_and_local_service_are_declared(self) -> None:
        config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        dependencies = config["project"]["dependencies"]
        compose = (ROOT / "infrastructure" / "compose.yaml").read_text(encoding="utf-8")

        self.assertTrue(any(value.startswith("minio") for value in dependencies))
        self.assertIn(
            "quay.io/minio/minio:RELEASE.2025-09-07T16-13-09Z",
            compose,
        )
        self.assertIn("${STORAGE_ACCESS_KEY:?", compose)
        self.assertIn("${STORAGE_SECRET_KEY:?", compose)
        self.assertIn('"127.0.0.1:${MINIO_API_HOST_PORT:-9000}:9000"', compose)

    def test_frontend_scripts_are_registered(self) -> None:
        package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
        self.assertIn("build:frontend", package["scripts"])
        self.assertIn("lint:frontend", package["scripts"])
        self.assertIn("test:e2e", package["scripts"])
        self.assertIn("test:frontend", package["scripts"])
        self.assertIn("typecheck:frontend", package["scripts"])

    def test_environment_template_contains_no_secret_values(self) -> None:
        assignments = [
            line.split("=", 1)
            for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")
        ]
        sensitive = ("PASSWORD", "SECRET", "TOKEN", "API_KEY")
        self.assertFalse(
            [
                value
                for key, value in assignments
                if any(word in key for word in sensitive) and value
            ]
        )

    def test_shared_task_runner_exposes_required_tasks(self) -> None:
        tasks = load_module("tasks", ROOT / "scripts" / "tasks.py")
        self.assertTrue(
            {"setup-runtime", "setup-dev", "lint", "typecheck", "test", "validate"}
            <= set(tasks.TASKS)
        )

    def test_ci_workflow_is_sha_pinned(self) -> None:
        validator = load_module("validate_ci", ROOT / "scripts" / "validate_ci.py")
        validator.validate_workflow(validator.WORKFLOW.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
