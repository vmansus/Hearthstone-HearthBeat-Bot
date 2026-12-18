# Development and publication rules

- GitHub `main` is authoritative. Work on a named `codex/*`, `feat/*`, `fix/*`, `ci/*` or similar branch; never push directly to main.
- Use Conventional Commits and a matching PR title. Every PR must increase `src/app_identity.py:PRODUCT_VERSION`; every main merge automatically builds and releases that version.
- Open a draft PR during work. Do not merge until `policy`, `windows-tests` and `windows-build` are successful and review discussions are resolved. Merge manually with squash and the exact reviewed head SHA; do not use admin bypasses.
- The repository currently has one maintainer. Approval count is zero to avoid self-review deadlock; PR and status-check requirements still apply. Add one required independent approval when another maintainer is available.
- Official binaries must be built and published by `.github/workflows/ci.yml`. Local checks are allowed; do not upload locally produced EXEs as official releases or overwrite release assets/tags.
- PR workflows have read-only repository permissions and no release credentials. Keep Actions pinned to full commit SHAs. Never run public PR code on a self-hosted runner.
- Native build contracts contain interface declarations only. Never distribute the contract DLLs or installed game assemblies. Preserve the ABI gate; client integration changes need separate compatibility evidence.
- When changing a client-loaded component, increase its versioned assembly name and update all build/package/runtime references. A new updater package must not silently reuse an old component identity already loaded in the game process.
- Do not stop, replace, foreground or move the real mouse for an active user game while working on development or CI. Packaged diagnostics use isolated user data and a separate desktop.
- Follow the publication/privacy gates, preserve required third-party notices, and distinguish regression checks from live gameplay verification.
