import importlib.util
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "validate_repo.py"
SPEC = importlib.util.spec_from_file_location("validate_repo", SCRIPT)
validate_repo = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(validate_repo)


class ControlParserTests(unittest.TestCase):
    def test_parses_multiple_paragraphs_and_folded_fields(self):
        text = "Package: sample\nDescription: first line\n second line\n\nPackage: other\nVersion: 1"
        records = validate_repo.parse_control(text, "test")
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["Description"], "first line\nsecond line")
        self.assertEqual(records[1]["Package"], "other")

    def test_rejects_duplicate_fields(self):
        with self.assertRaises(validate_repo.ValidationError):
            validate_repo.parse_control("Package: first\nPackage: second", "test")

    def test_rejects_orphan_continuation(self):
        with self.assertRaises(validate_repo.ValidationError):
            validate_repo.parse_control(" continuation", "test")

    def test_rejects_malformed_field(self):
        with self.assertRaises(validate_repo.ValidationError):
            validate_repo.parse_control("not-a-control-field", "test")


class RepositoryPathTests(unittest.TestCase):
    def test_rejects_paths_outside_debs(self):
        for filename in ("../Packages", "./Packages", "./debs/../../outside.deb"):
            with self.subTest(filename=filename):
                with self.assertRaises(validate_repo.ValidationError):
                    validate_repo.package_path_for(filename)

    def test_rejects_windows_path_separator(self):
        with self.assertRaises(validate_repo.ValidationError):
            validate_repo.package_path_for("./debs/..\\outside.deb")


class MetadataValidationTests(unittest.TestCase):
    def test_package_name_policy_pattern(self):
        self.assertRegex("valid.package-1", validate_repo.PACKAGE_NAME_RE)
        self.assertIsNone(validate_repo.PACKAGE_NAME_RE.fullmatch("Invalid.Package"))

    def test_sha256_pattern(self):
        self.assertRegex("a" * 64, validate_repo.SHA256_RE)
        self.assertIsNone(validate_repo.SHA256_RE.fullmatch("not-a-hash"))


if __name__ == "__main__":
    unittest.main()
