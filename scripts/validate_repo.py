#!/usr/bin/env python3
"""Validate committed APT indexes against the Debian archives in ./debs."""

from __future__ import annotations

import argparse
import bz2
import gzip
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEBS_DIR = ROOT / "debs"
PACKAGES_FILE = ROOT / "Packages"
COMPRESSED_INDEXES = {
    ROOT / "Packages.gz": "gzip",
    ROOT / "Packages.bz2": "bzip2",
}
SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
PACKAGE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]+$")


class ValidationError(Exception):
    """Raised when repository metadata or package files are inconsistent."""


def parse_control(text: str, source: str) -> list[dict[str, str]]:
    """Parse Debian control paragraphs, preserving folded continuation lines."""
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
        if line.startswith((" ", "\t")):
            if previous_key is None:
                raise ValidationError(
                    f"{source}:{line_number}: continuation without a field"
                )
            fields[previous_key] += "\n" + line[1:]
            continue
        if ":" not in line:
            raise ValidationError(f"{source}:{line_number}: malformed control field")

        key, value = line.split(":", 1)
        if not key or key in fields or any(ch.isspace() for ch in key):
            raise ValidationError(
                f"{source}:{line_number}: invalid or duplicate field {key!r}"
            )
        fields[key] = value.lstrip()
        previous_key = key

    finish_record()
    return records


def package_path_for(filename: str) -> Path:
    """Resolve an index path and ensure it stays inside debs/."""
    if not filename.startswith("./debs/") or "\\" in filename:
        raise ValidationError(f"Unsafe package Filename: {filename!r}")

    candidate = ROOT / filename[2:]
    if candidate.is_symlink():
        raise ValidationError(f"Package path must not be a symlink: {filename}")

    resolved = candidate.resolve()
    try:
        resolved.relative_to(DEBS_DIR.resolve())
    except ValueError as exc:
        raise ValidationError(f"Package path escapes debs/: {filename!r}") from exc

    if not resolved.is_file() or resolved.suffix != ".deb":
        raise ValidationError(f"Package file is missing or invalid: {filename}")
    return resolved


def run_control_fields(path: Path, filename: str) -> dict[str, str]:
    try:
        result = subprocess.run(
            ["dpkg-deb", "-f", str(path)],
            check=True,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as exc:
        raise ValidationError("dpkg-deb is unavailable; install dpkg-dev.") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.strip() or str(exc)
        raise ValidationError(f"Invalid Debian package {filename}: {detail}") from exc

    records = parse_control(result.stdout, filename)
    if len(records) != 1:
        raise ValidationError(f"Could not parse control metadata from {filename}")
    return records[0]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def all_deb_files() -> set[str]:
    files: set[str] = set()
    for path in DEBS_DIR.rglob("*.deb"):
        relative = path.relative_to(ROOT).as_posix()
        if path.is_symlink():
            raise ValidationError(f"Symlinked Debian package is not allowed: {relative}")
        if not path.is_file():
            raise ValidationError(f"Package path is not a regular file: {relative}")
        files.add("./" + relative)
    return files


def validate_index(index_text: str) -> tuple[int, set[str], set[str]]:
    records = parse_control(index_text, "Packages")
    if not records:
        raise ValidationError("The Packages index is empty.")

    indexed_files: set[str] = set()
    identities: set[tuple[str, str, str]] = set()
    architectures: set[str] = set()
    required = ("Package", "Version", "Architecture", "Filename", "Size", "SHA256")

    for number, record in enumerate(records, start=1):
        missing = [field for field in required if not record.get(field)]
        if missing:
            raise ValidationError(
                f"Index record {number} is missing: {', '.join(missing)}"
            )

        identity = (record["Package"], record["Version"], record["Architecture"])
        if identity in identities:
            raise ValidationError(
                f"Duplicate package identity: {identity[0]} {identity[1]} ({identity[2]})"
            )
        identities.add(identity)
        architectures.add(record["Architecture"])

        filename = record["Filename"]
        if filename in indexed_files:
            raise ValidationError(f"Duplicate Filename in index: {filename}")
        indexed_files.add(filename)

        package_path = package_path_for(filename)
        try:
            expected_size = int(record["Size"])
        except ValueError as exc:
            raise ValidationError(f"Invalid Size for {filename}") from exc
        if expected_size != package_path.stat().st_size:
            raise ValidationError(f"Size mismatch for {filename}")

        expected_hash = record["SHA256"]
        if not SHA256_RE.fullmatch(expected_hash):
            raise ValidationError(f"Invalid SHA256 value for {filename}")
        if expected_hash.lower() != sha256_file(package_path):
            raise ValidationError(f"SHA256 mismatch for {filename}")

        archive = run_control_fields(package_path, filename)
        for field in ("Package", "Version", "Architecture"):
            if archive.get(field) != record[field]:
                raise ValidationError(
                    f"{field} mismatch for {filename}: "
                    f"index={record[field]!r}, archive={archive.get(field)!r}"
                )

        package_name = record["Package"]
        if not PACKAGE_NAME_RE.fullmatch(package_name):
            print(
                f"WARNING: {package_name!r} is not a valid lowercase Debian package name; "
                "the package archive itself must be corrected.",
                file=sys.stderr,
            )

    actual_files = all_deb_files()
    unindexed = sorted(actual_files - indexed_files)
    missing_files = sorted(indexed_files - actual_files)
    if unindexed:
        raise ValidationError("Unindexed .deb files: " + ", ".join(unindexed))
    if missing_files:
        raise ValidationError("Missing .deb files: " + ", ".join(missing_files))

    return len(records), indexed_files, architectures


def check_compressed_indexes(index_text: str) -> None:
    for path, algorithm in COMPRESSED_INDEXES.items():
        if not path.is_file():
            raise ValidationError(f"{path.name} is missing.")
        try:
            if algorithm == "gzip":
                with gzip.open(path, "rt", encoding="utf-8") as handle:
                    decoded = handle.read()
            else:
                with bz2.open(path, "rt", encoding="utf-8") as handle:
                    decoded = handle.read()
        except (OSError, EOFError) as exc:
            raise ValidationError(f"{path.name} is corrupt: {exc}") from exc
        if decoded != index_text:
            raise ValidationError(f"{path.name} does not match Packages.")


def validate_release_architectures(architectures: set[str]) -> None:
    release = ROOT / "Release"
    if not release.is_file():
        raise ValidationError("Release metadata is missing.")
    records = parse_control(release.read_text(encoding="utf-8"), "Release")
    if len(records) != 1:
        raise ValidationError("Release metadata is malformed.")
    declared = set(records[0].get("Architectures", "").split())
    if declared != architectures:
        raise ValidationError(
            "Release Architectures does not match Packages. "
            f"declared={sorted(declared)}, actual={sorted(architectures)}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check-index",
        action="store_true",
        help="explicitly check Packages and both compressed indexes (the default)",
    )
    parser.add_argument(
        "--check-release",
        action="store_true",
        help="check that Release advertises exactly the architectures in Packages",
    )
    args = parser.parse_args()

    try:
        if not PACKAGES_FILE.is_file():
            raise ValidationError("Packages is missing.")
        index_text = PACKAGES_FILE.read_text(encoding="utf-8")
        count, _, architectures = validate_index(index_text)
        check_compressed_indexes(index_text)
        print("OK: Packages.gz and Packages.bz2 match Packages.")

        if args.check_release:
            validate_release_architectures(architectures)
            print("OK: Release architectures match Packages.")

        print(f"OK: validated {count} package records and all .deb files.")
        return 0
    except (OSError, UnicodeError, ValidationError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
