# loksum iOS Package Repository

This repository hosts a static APT package source for Sileo and compatible package managers.

- **APT source:** https://loksum619.github.io/repo/
- **Add to Sileo:** [Open the Sileo source link](sileo://source/https://loksum619.github.io/repo/)

## Adding or updating a package

1. Place the Debian package archive in the debs/ directory.
2. Check that its Debian control metadata is correct (Package, Version, and Architecture).
3. Submit the change to main. The package-index workflow regenerates Packages, Packages.gz, and Packages.bz2 when package files, index metadata, or the generator changes.
4. The validation workflow checks package metadata and file integrity in pull requests.

To run the integrity check locally, install dpkg-dev and run:

    python3 scripts/validate_repo.py

To regenerate the canonical Packages index and verify that it matches the package archives:

    python3 scripts/validate_repo.py --write-index --check-index

The index generator uses the package name reported by dpkg-deb. If a package archive contains a package-name case mismatch, the index is normalized to the archive's canonical value; the .deb itself is not modified.

## What the checks cover

The validator checks that every .deb is indexed exactly once, every index entry points to a file inside debs/, file sizes and SHA-256 hashes match, and the package name, version, and architecture agree with the actual Debian archive.

These checks verify repository consistency only. They do not establish that a package is safe, authentic, correctly licensed, or authorized for redistribution.

## Redistribution and package safety

Only publish packages that you own or have explicit permission to redistribute. Do not upload cracked applications, modified paid-app binaries, or other material that infringes a developer's rights. For third-party packages, retain the upstream project URL, author attribution, and applicable licence information. Review each package's provenance before publishing it.

## Repository layout

- debs/ — Debian package archives.
- Packages — plain-text APT package index.
- Packages.gz and Packages.bz2 — compressed copies of the package index.
- Release — APT repository release metadata.
- index.html — GitHub Pages landing page.
- .github/workflows/update_repo.yml — rebuilds package indexes after package or generator changes on main.
- .github/workflows/repo_validation.yml — validates package files in pull requests.
- scripts/validate_repo.py — package-index and archive integrity checker.
