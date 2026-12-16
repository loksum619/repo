#!/usr/bin/env python3
"""Validate a static APT repository against its Debian archives and indexes."""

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
            "dpkg-scanpackages is unavailable; install dpkg-dev."
        ) from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.strip() or str(exc)
        raise ValidationError(f"dpkg-scanpackages failed: {detail}") from exc
    return result.stdout


def canonicalize_package_names(index_text: str) -> str:
    """Use the Package identifier actually stored in each .deb archive."""
    paragraphs = [p for p in index_text.strip().split("\n\n") if p.strip()]
    normalized: list[str] = []

    for number, paragraph in enumerate(paragraphs, start=1):
        records = parse_control(paragraph, f"generated Packages record {number}")
        if len(records) != 1:
            raise ValidationError(f"Could not parse generated record {number}")
        record = records[0]
        filename = record.get("Filename", "")
        archive = run_control_fields(package_path_for(filename), filename)
        archive_name = archive.get("Package", "")
        index_name = record.get("Package", "")

        if not archive_name or not index_name:
            raise ValidationError(f"Missing Package field for {filename}")
        if index_name != archive_name:
            if index_name.casefold() != archive_name.casefold():
                raise ValidationError(
                    f"Package identifier mismatch for {filename}: "
                    f"index={index_name!r}, archive={archive_name!r}"
                )
            lines = paragraph.splitlines()
            for line_number, line in enumerate(lines):
                if line.startswith("Package:"):
                    lines[line_number] = f"Package: {archive_name}"
                    break
            else:
                raise ValidationError(f"Package field not found for {filename}")
            paragraph = "\n".join(lines)

        normalized.append(paragraph)

    if not normalized:
        raise ValidationError("The generated Packages index is empty.")
    return "\n\n".join(normalized) + "\n"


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
    records = parse_control(index_text, "generated Packages index")
    if not records:
        raise ValidationError("The generated Packages index is empty.")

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


def expected_compressed_indexes(index_text: str) -> dict[Path, bytes]:
    raw = index_text.encode("utf-8")
    return {
        ROOT / "Packages.gz": gzip.compress(raw, compresslevel=9, mtime=0),
        ROOT / "Packages.bz2": bz2.compress(raw, compresslevel=9),
    }


def check_committed_indexes(index_text: str) -> None:
    if not PACKAGES_FILE.is_file():
        raise ValidationError("Packages is missing.")
    committed = PACKAGES_FILE.read_text(encoding="utf-8")
    if committed != index_text:
        raise ValidationError(
            "Packages is stale or differs from the generated index. "
            "Run: python3 scripts/validate_repo.py --write-index"
        )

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
            raise ValidationError(
                f"{path.name} does not match Packages. "
                "Run: python3 scripts/validate_repo.py --write-index"
            )


def write_indexes(index_text: str) -> None:
    PACKAGES_FILE.write_text(index_text, encoding="utf-8")
    for path, payload in expected_compressed_indexes(index_text).items():
        path.write_bytes(payload)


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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check-index",
        action="store_true",
        help="check Packages and both compressed indexes against the .deb files",
    )
    mode.add_argument(
        "--write-index",
        action="store_true",
        help="regenerate Packages, Packages.gz, and Packages.bz2 from .deb files",
    )
    parser.add_argument(
        "--check-release",
        action="store_true",
        help="check that Release advertises exactly the architectures in Packages",
    )
    args = parser.parse_args()

    try:
        index_text = canonicalize_package_names(generated_index())
        count, _, architectures = validate_index(index_text)

        if args.write_index:
            write_indexes(index_text)
            print("OK: wrote Packages, Packages.gz, and Packages.bz2.")
        else:
            check_committed_indexes(index_text)
            print("OK: committed and compressed indexes match generated metadata.")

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
