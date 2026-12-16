# loksum iOS Package Repository

This repository is a static APT source intended for Sileo and compatible package managers.

- **APT source:** https://loksum619.github.io/repo/
- **Add to Sileo:** [Open the Sileo source link](sileo://source/https://loksum619.github.io/repo/)

## Repository layout

- debs/ — Debian package archives.
- Packages — plain-text APT package index.
- Packages.gz and Packages.bz2 — compressed copies of the index.
- Release — repository release metadata.
- index.html — GitHub Pages landing page.
- .github/workflows/repo_validation.yml — pull-request checks.
- .github/workflows/update_repo.yml — existing package-index automation.
- scripts/validate_repo.py — read-only repository integrity checker.
- tests/ — validator unit tests.

## Validation

Install Debian packaging tools (dpkg-dev) and use Python 3.10 or newer.

Validate every indexed archive, file size, SHA-256 digest, package identity, file coverage, compressed index, and Release architecture declaration:

    python3 scripts/validate_repo.py --check-index --check-release

Run the validator's unit tests:

    python3 -m unittest discover -s tests -v

The validator is deliberately read-only. It does not rewrite Packages or the compressed indexes. This prevents a check operation from silently replacing the repository's published package catalog. Any index regeneration should be reviewed separately and must not include packages without redistribution permission.

Invalid Debian package names are reported as warnings because correcting a package control archive requires rebuilding the corresponding .deb. The validator does not modify files under debs/.

## Automation behaviour

The package-index publisher is manual-only. Before it generates or publishes a new index, the operator must explicitly confirm in the GitHub Actions input that every package in the public index is owned or authorized for redistribution. Automatic publishing on every debs/ push is disabled. The workflow uses serialized runs, a pinned checkout action, fail-fast shell execution, and deterministic gzip output.

Pull requests run the validation workflow when repository, index, workflow, test, or package files change. The validation workflow is read-only and does not publish packages.

## Security and trust

**This repository currently does not publish a signed InRelease or Release.gpg file.** The Release file also does not contain the checksum sections needed for a complete signed APT metadata chain. A package SHA-256 inside Packages alone does not authenticate the index itself. Treat this source as an unsigned repository; do not rely on it for security-sensitive installations until signed Release metadata and client-side key verification are configured.

A signing workflow requires a dedicated repository signing key, its public key distributed to users, and the private key/passphrase stored as GitHub Actions secrets. Never commit a private key or paste it into an issue, pull request, or chat.

Only publish packages that you own or have explicit permission to redistribute. Retain upstream attribution and licence information for third-party software. Repository integrity checks do not establish package provenance, safety, authenticity, or redistribution rights.
