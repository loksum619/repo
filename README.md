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
- scripts/validate_repo.py — repository integrity checker.
- tests/ — validator unit tests.

## Validation

Install Debian packaging tools (dpkg-dev) and use Python 3.10 or newer.

Check that the committed plain and compressed indexes match the Debian archives, and that Release advertises the architectures present in the index:

    python3 scripts/validate_repo.py --check-index --check-release

Run the validator's unit tests:

    python3 -m unittest discover -s tests -v

Regenerate all three package indexes from the archives:

    python3 scripts/validate_repo.py --write-index

The write command updates Packages, Packages.gz, and Packages.bz2 together. Run the check command afterwards before committing.

The validator checks package metadata, index identity, file coverage, file size, SHA-256, compressed-index consistency, and Release architecture consistency. Invalid Debian package names are reported as warnings because correcting the package control archive requires rebuilding the corresponding .deb.

## Automation behaviour

The current index-update workflow runs when files under debs/ change on main, or when manually dispatched from GitHub Actions. It does not automatically run when Packages, Release, or the validator changes. Pull requests run the validation workflow when repository, index, workflow, test, or package files change.

The update workflow is retained as the existing publisher; it has not been expanded as part of the validation changes. Review workflow runs after any manual dispatch.

## Security and trust

**This repository currently does not publish a signed InRelease or Release.gpg file.** The Release file also does not yet contain the checksum sections needed for a complete signed APT metadata chain. A package SHA-256 inside Packages alone does not authenticate the index itself. Treat this source as an unsigned repository; do not rely on it for security-sensitive installations until signed Release metadata and client-side key verification are configured.

A signing workflow requires a dedicated repository signing key, its public key distributed to users, and the private key/passphrase stored as GitHub Actions secrets. Never commit a private key or paste it into an issue, pull request, or chat.

Only publish packages that you own or have explicit permission to redistribute. Retain upstream attribution and licence information for third-party software. Repository integrity checks do not establish package provenance, safety, authenticity, or redistribution rights.
