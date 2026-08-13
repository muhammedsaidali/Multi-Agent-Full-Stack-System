from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "validate_baseline_assets",
    ROOT / "scripts" / "validate_baseline_assets.py",
)
assert SPEC and SPEC.loader
VALIDATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VALIDATOR)


class BaselineAssetTests(unittest.TestCase):
    def test_dataset(self) -> None:
        VALIDATOR.validate_dataset(VALIDATOR.load_cases())

    def test_documents(self) -> None:
        VALIDATOR.validate_documents()

    def test_images(self) -> None:
        VALIDATOR.validate_images()


if __name__ == "__main__":
    unittest.main()
