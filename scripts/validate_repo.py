#!/usr/bin/env python3
"""Validate that the APT index accurately describes every .deb in ./debs."""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEBS_DIR = ROOT / "debs"
PACKAGES_FILE = ROOT / "Packages"
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class ValidationError(Exception):
    """Raised when repository metadata or package files are inconsistent."""


def parse_control(text: str, source: str) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    fields: dict[str, str] = {}
    previous_key: str | None = None

    def finish_record() -> None:
        nonlocal fields, previous_key
        if fields:
            records.append(fields)
        fields = {}
        previous_key = None

    for line_number, line in enumerate(text.splitlines(), start=1):
        if not line:
            finish_record()
            continue

        if line[0] in " \t":
            if previous_key is None:
                raise ValidationError(
                    f"{source}:{line_number}: continuation without a field"
                )
            fields[previous_key] += "\n" + line[1:]
            continue

        if ":" not in line:
            raise ValidationError(f"{source}:{line_number}: malformed control field")

        key, value = line.split(":", 1)
        if not key or key in fields:
            raise ValidationError(
                f"{source}:{line_number}: empty or duplicate field {key!r}"
            )
        fields[key] = value.lstrip()
        previous_key = key

    finish_record()
    return records


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def generated_index() -> str:
    if not DEBS_DIR.is_dir():
        raise ValidationError("The debs/ directory is missing.")

    try:
        result = subprocess.run(
            ["dpkg-scanpackages", "-m", "./debs"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise ValidationError(
            "dpkg-scanpackages is not installed. Install the dpkg-dev package."
        ) from exc
    except subprocess.CalledProcessError as exc:
        message = exc.stderr.strip() or str(exc)
        raise ValidationError(f"dpkg-scanpackages failed: {message}") from exc

    return result.stdout


def validate_index(index_text: str) -> tuple[int, set[str]]:
    records = parse_control(index_text, "generated Packages index")
    if not records:
        raise ValidationError("The generated Packages index is empty.")

    indexed_files: set[str] = set()
    package_identities: set[tuple[str, str, str]] = set()
    deb_root = DEBS_DIR.resolve()

    required_fields = ("Package", "Version", "Architecture", "Filename", "Size", "SHA256")

    for number, record in enumerate(records, start=1):
        missing = [field for field in required_fields if not record.get(field)]
        if missing:
            raise ValidationError(
                f"Index record {number} is missing required fields: {', '.join(missing)}"
            )

        identity = (
            record["Package"],
            record["Version"],
            record["Architecture"],
        )
        if identity in package_identities:
            raise ValidationError(
                "Duplicate package identity: "
                f"{identity[0]} {identity[1]} ({identity[2]})"
            )
        package_identities.add(identity)

        filename = record["Filename"]
        if not filename.startswith("./debs/") or "\\" in filename:
            raise ValidationError(
                f"Unsafe Filename in record {number}: {filename!r}"
            )

        relative_path = Path(filename[2:])
        package_path = (ROOT / relative_path).resolve()
        try:
            package_path.relative_to(deb_root)
        except ValueError as exc:
            raise ValidationError(
                f"Package path escapes debs/: {filename!r}"
            ) from exc

        if not package_path.is_file() or package_path.is_symlink():
            raise ValidationError(
                f"Package file is missing or is not a regular file: {filename}"
            )
        if filename in indexed_files:
            raise ValidationError(f"Duplicate Filename in index: {filename}")
        indexed_files.add(filename)

        try:
            expected_size = int(record["Size"])
        except ValueError as exc:
            raise ValidationError(
                f"Invalid Size in record {number}: {record['Size']!r}"
            ) from exc

        actual_size = package_path.stat().st_size
        if expected_size != actual_size:
            raise ValidationError(
                f"Size mismatch for {filename}: index={expected_size}, file={actual_size}"
            )

        expected_hash = record["SHA256"]
        if not SHA256_RE.fullmatch(expected_hash):
            raise ValidationError(f"Invalid SHA256 value for {filename}")
        actual_hash = sha256_file(package_path)
        if expected_hash.lower() != actual_hash:
            raise ValidationError(f"SHA256 mismatch for {filename}")

        try:
            metadata = subprocess.run(
                [
                    "dpkg-deb",
                    "-f",
                    str(package_path),
                    "Package",
                    "Version",
                    "Architecture",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
        except FileNotFoundError as exc:
            raise ValidationError(
                "dpkg-deb is not installed. Install the dpkg package."
            ) from exc
        except subprocess.CalledProcessError as exc:
            message = exc.stderr.strip() or str(exc)
            raise ValidationError(f"Invalid Debian package {filename}: {message}") from exc

        actual_fields = parse_control(metadata.stdout, filename)
        if len(actual_fields) != 1:
            raise ValidationError(f"Could not read control metadata from {filename}")

        actual = actual_fields[0]
        for field in ("Package", "Version", "Architecture"):
            if actual.get(field) != record[field]:
                raise ValidationError(
                    f"{field} mismatch for {filename}: "
                    f"index={record[field]!r}, package={actual.get(field)!r}"
                )

    actual_files = {
        "./debs/" + path.relative_to(DEBS_DIR).as_posix()
        for path in DEBS_DIR.rglob("*.deb")
        if path.is_file() and not path.is_symlink()
    }

    unindexed = sorted(actual_files - indexed_files)
    missing = sorted(indexed_files - actual_files)
    if unindexed:
        raise ValidationError(
            "Debian packages missing from the generated index: " + ", ".join(unindexed)
        )
    if missing:
        raise ValidationError(
            "The index references packages not present in debs/: " + ", ".join(missing)
        )

    return len(records), indexed_files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check-index",
        action="store_true",
        help="also require the committed Packages file to match the generated index",
    )
    args = parser.parse_args()

    try:
        generated = generated_index()
        count, _ = validate_index(generated)

        if args.check_index:
            if not PACKAGES_FILE.is_file():
                raise ValidationError("The committed Packages file is missing.")
            committed = PACKAGES_FILE.read_text(encoding="utf-8")
            if committed != generated:
                raise ValidationError(
                    "Packages is out of date. Regenerate it with "
                    "dpkg-scanpackages -m ./debs > Packages."
                )

        print(f"OK: validated {count} package records and every .deb file.")
        if args.check_index:
            print("OK: committed Packages matches the generated index.")
        return 0
    except (OSError, ValidationError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
