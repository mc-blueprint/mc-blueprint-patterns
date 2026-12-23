"""複数セル建築イディオムメタデータのスキーマおよび整合性検証テスト。"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import validate_idioms  # noqa: E402


class TestIdiomCatalogs(unittest.TestCase):
    def test_repo_idioms_pass_validation(self) -> None:
        errors = validate_idioms.validate_idiom_catalogs(REPO_ROOT)
        self.assertEqual(errors, [])

    def test_all_existing_styles_covered_with_expected_categories(self) -> None:
        expected_categories = {"window", "shutter", "entrance", "eave", "decoration"}
        for style in ("japanese", "medieval", "modern"):
            data = validate_idioms._load_yaml_strict(REPO_ROOT / "idioms" / f"{style}.yaml")
            self.assertEqual(data["formatVersion"], 1)
            self.assertEqual(data["style"], style)
            categories = {item["category"] for item in data["idioms"]}
            self.assertTrue(
                expected_categories.issubset(categories),
                f"{style}: missing categories {expected_categories - categories}",
            )

    def _copy_repo_to_temp(self) -> Path:
        tmp = Path(tempfile.mkdtemp(prefix="idioms_test_"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        for name in ("schemas", "styles", "modules", "idioms"):
            shutil.copytree(REPO_ROOT / name, tmp / name)
        return tmp

    def test_rejects_unknown_key(self) -> None:
        tmp = self._copy_repo_to_temp()
        target = tmp / "idioms" / "modern.yaml"
        target.write_text(target.read_text(encoding="utf-8") + "\nunknown_key: 1\n", encoding="utf-8")
        errors = validate_idioms.validate_idiom_catalogs(tmp)
        self.assertTrue(any("Additional properties" in e for e in errors), errors)

    def test_rejects_duplicate_yaml_key(self) -> None:
        tmp = self._copy_repo_to_temp()
        target = tmp / "idioms" / "modern.yaml"
        target.write_text(
            "formatVersion: 1\nstyle: modern\nstyle: modern\nidioms: []\n",
            encoding="utf-8",
        )
        errors = validate_idioms.validate_idiom_catalogs(tmp)
        self.assertTrue(any("duplicate key" in e for e in errors), errors)

    def test_rejects_nan_value(self) -> None:
        tmp = self._copy_repo_to_temp()
        target = tmp / "idioms" / "modern.yaml"
        content = target.read_text(encoding="utf-8").replace("min_bay_width: 3", "min_bay_width: .nan", 1)
        target.write_text(content, encoding="utf-8")
        errors = validate_idioms.validate_idiom_catalogs(tmp)
        self.assertTrue(any("NaN/Infinity" in e for e in errors), errors)

    def test_rejects_width_exceeding_min_bay_width(self) -> None:
        tmp = self._copy_repo_to_temp()
        target = tmp / "idioms" / "medieval.yaml"
        content = target.read_text(encoding="utf-8").replace("min_bay_width: 3", "min_bay_width: 2", 1)
        target.write_text(content, encoding="utf-8")
        errors = validate_idioms.validate_idiom_catalogs(tmp)
        self.assertTrue(any("占有幅" in e for e in errors), errors)

    def test_rejects_overlapping_parts(self) -> None:
        tmp = self._copy_repo_to_temp()
        target = tmp / "idioms" / "medieval.yaml"
        content = target.read_text(encoding="utf-8").replace(
            "bounds: [[1, 1, 0], [1, 2, 0]]",
            "bounds: [[-1, 1, 0], [-1, 2, 0]]",
            1,
        )
        target.write_text(content, encoding="utf-8")
        errors = validate_idioms.validate_idiom_catalogs(tmp)
        self.assertTrue(any("占有セルが重複" in e for e in errors), errors)

    def test_rejects_unknown_related_module(self) -> None:
        tmp = self._copy_repo_to_temp()
        target = tmp / "idioms" / "japanese.yaml"
        content = target.read_text(encoding="utf-8").replace(
            "japanese.engawa_bay",
            "japanese.nonexistent_module",
            1,
        )
        target.write_text(content, encoding="utf-8")
        errors = validate_idioms.validate_idiom_catalogs(tmp)
        self.assertTrue(any("nonexistent_module" in e for e in errors), errors)

    def test_rejects_missing_style_catalog(self) -> None:
        tmp = self._copy_repo_to_temp()
        (tmp / "idioms" / "japanese.yaml").unlink()
        errors = validate_idioms.validate_idiom_catalogs(tmp)
        self.assertTrue(any("japanese" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
