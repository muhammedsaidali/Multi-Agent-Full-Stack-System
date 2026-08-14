from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class RepositoryLayoutTests(unittest.TestCase):
    def test_required_directories_exist(self) -> None:
        required = (
            "apps/api/middleware",
            "apps/api/routes",
            "apps/worker/tasks",
            "apps/web/app",
            "apps/web/components",
            "apps/web/hooks",
            "apps/web/services",
            "apps/web/types",
            "packages/domain",
            "packages/storage/repositories",
            "packages/ingestion/parsers",
            "packages/retrieval",
            "packages/models",
            "packages/agent_graph/agents",
            "packages/agent_graph/nodes",
            "packages/observability",
            "evaluations/datasets",
            "evaluations/retrieval",
            "evaluations/generation",
            "evaluations/agent",
            "tests/unit",
            "tests/integration",
            "tests/end_to_end",
            "tests/evaluation",
            "tests/security",
            "infrastructure/docker",
            "infrastructure/migrations",
            "scripts",
            "legacy",
        )
        missing = [path for path in required if not (ROOT / path).is_dir()]
        self.assertEqual(missing, [])

    def test_legacy_prototype_is_self_contained(self) -> None:
        required = (
            "README.md",
            "requirements.txt",
            "Modelfile",
            "start_ollama.bat",
            "app.py",
            "advanced_engine.py",
        )
        missing = [name for name in required if not (ROOT / "legacy" / name).is_file()]
        self.assertEqual(missing, [])

    def test_planned_module_placeholders_exist(self) -> None:
        required = (
            "apps/api/main.py",
            "apps/api/dependencies.py",
            "apps/worker/main.py",
            "packages/domain/models.py",
            "packages/domain/enums.py",
            "packages/domain/exceptions.py",
            "packages/storage/database.py",
            "packages/storage/object_storage.py",
            "packages/storage/qdrant.py",
            "packages/ingestion/pipeline.py",
            "packages/ingestion/chunking.py",
            "packages/ingestion/embeddings.py",
            "packages/retrieval/dense.py",
            "packages/retrieval/sparse.py",
            "packages/retrieval/fusion.py",
            "packages/retrieval/reranker.py",
            "packages/retrieval/grader.py",
            "packages/retrieval/service.py",
            "packages/models/gateway.py",
            "packages/models/ollama_provider.py",
            "packages/models/structured_output.py",
            "packages/agent_graph/graph.py",
            "packages/agent_graph/state.py",
            "packages/observability/logging.py",
            "packages/observability/tracing.py",
            "packages/observability/metrics.py",
            "evaluations/run_evaluation.py",
            "infrastructure/compose.yaml",
        )
        missing = [path for path in required if not (ROOT / path).is_file()]
        self.assertEqual(missing, [])

    def test_prototype_entry_points_are_not_at_repository_root(self) -> None:
        self.assertFalse((ROOT / "app.py").exists())
        self.assertFalse((ROOT / "advanced_engine.py").exists())

    def test_frontend_validation_files_exist(self) -> None:
        required = (
            "package.json",
            "tsconfig.json",
            "eslint.config.mjs",
            "apps/web/types/foundation.ts",
        )
        missing = [path for path in required if not (ROOT / path).is_file()]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
