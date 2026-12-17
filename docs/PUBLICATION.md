# Publication checks

**Use it at your own risk.** Automated play can result in account restrictions, incorrect actions, losses or crashes. This software is experimental, unsigned and unaffiliated with the game or recommendation provider. No claim of universal compatibility, account safety or zero disclosure is made.

## Source boundary

The public repository is initialized from the curated export, with a new Git history. The development checkout, old Git history, personal settings, credentials, logs, screenshots, runtime packets, databases, model caches and installed game assemblies are not uploaded. Commits use the public project identity, not a local machine username or private email.

Paths used by the application are discovered from the bound installation, application resource directory, environment variables and the current user's data directory. Generic installation paths and synthetic test paths are examples/defaults, not developer-specific directories. Configuration is local; the project does not require a developer account, private model service or developer machine.

OCR models are included in binary releases and provisioned explicitly during source builds. The component recommendation source reads the separately installed box. No private model endpoint or API credential is embedded. Third-party packages may have their own documented network/update behavior; offline behavior of every dependency is not guaranteed.

## Automated gates

```powershell
.venv/Scripts/python.exe tools/verify_source_release.py
.venv/Scripts/python.exe tools/audit_publication.py
```

The release build additionally inspects the decompressed payload, nested Python archives, Python code objects, launcher code, private path markers and excluded files. Python `__pycache__`, loose `.pyc` and native PDB files are omitted. Project DLLs are rebuilt without debug symbols, with mapped source paths. The privacy report contains file names and categories, not matched secret values. A failed scan stops the build.

The EXE is then tested alone with isolated user data and without Python on PATH. UI checks run on a separate test desktop and include the sidebar brand fitting its available width. These tests do not start a game. Regression tests and dependency resolution checks are separate evidence, and cannot guarantee correct behavior in every game state or environment.

Some unchanged third-party wheels carry their upstream builders' paths in compiler metadata. The reviewed metadata manifest records exact content hashes and original downloaded wheel hashes for these files; matching upstream metadata is allowed without modifying the dependency. This exception never allows the current builder's private markers or credential matches. A C++ `highs_` symbol is distinguished from a standalone GitHub token, and certifi's public CA certificate bundle is retained.

## Licensing and assets

Project code is distributed under MIT with retained notices for code that remains derived from upstream. Third-party packages, runtime, model weights and card/game data retain their respective terms. The binary includes dependency license texts and a version inventory. Game assemblies and the optional external MESSAGE DLLs are not distributed.

The flame/pulse logo is project-original vector geometry; `tools/build_brand_assets.py` regenerates SVG, PNG and a multiresolution Windows icon. It does not reuse the official Hearthstone logo. See `THIRD_PARTY_NOTICES.md` for source links and `docs/dependency-provenance.md` for dependency boundaries.

## Reporting bugs safely

Before posting logs or screenshots, remove account names, BattleTags, local paths and any private information. Report the version, Windows scaling, game mode, recommendation source, expected behavior and the smallest relevant error excerpt. Never post credentials or full runtime packet captures.
