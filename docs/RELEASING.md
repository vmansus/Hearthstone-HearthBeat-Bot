# GitHub CI/CD and releases

Official release artifacts are built from source on GitHub-hosted Windows runners and published automatically after a reviewed merge to `main`. Local artifacts must not be uploaded as official releases. Public PR code never runs on a self-hosted runner and has no publication permissions.

## Branch and review controls

Use a named development branch and Conventional Commits. Every PR must bump `PRODUCT_VERSION` beyond main. Required checks are `policy`, `windows-tests` and `windows-build`; the branch must be up to date and review conversations resolved. Only manual squash merges are allowed. Administrators are subject to protection; force pushes and deletion of main are blocked.

The repository currently has one maintainer. PR approval count is deliberately zero because GitHub does not allow self-approval; this does not disable PR or check requirements. Set one independent approval once another maintainer is available. Settings are versioned in `.github/repository-settings.json`; an administrator can reapply them using `python tools/configure_repository.py --repo OWNER/REPO`.

## Automatic build and publication

`.github/workflows/ci.yml` runs the same tests and full EXE build for PRs and main. It installs pinned dependencies, builds all three native components, checks their ABI, provisions OCR models, packages from a fresh Python environment, scans the decompressed payload and embedded Python code, and launches the actual downloadable EXE in isolated diagnostics. No installed game, local DLL bundle or previous EXE is required. The three optional local reuse flags are rejected in GitHub builds.

The build uploads immutable artifacts bound to the workflow commit and run ID. Only a main push can enter the protected `release` environment. The publication job downloads that exact artifact ID, generates a GitHub provenance attestation, verifies the manifest and SHA-256 inventory, creates a draft Release, verifies uploaded asset digests and then publishes. A failing step leaves the Release unpublished. Existing assets and version tags are never overwritten.

Prerelease versions such as `0.3.0-rc5` produce prereleases; `X.Y.Z` produces a stable Release. Every main merge requires a new version. Release tags `v*` cannot be updated or deleted. Official outputs include the single EXE, source ZIP, checksums, sanitized verification/privacy reports and a commit-bound release manifest. Build provenance is not Windows Authenticode signing, and automated diagnostics do not establish live gameplay correctness.

Actions → **CI and Release** → **Run workflow** runs validation and creates a downloadable artifact; it does not publish. Publishing is reserved for a successfully checked main push. Failed runs may be rerun; an existing matching release is verified, not overwritten.

## Build contracts

`src/native_ui/contracts/` contains original interface/type declarations needed for compilation. Their assembly identities and public call signatures match the ABI recorded from the existing client-linked project component. They contain no game implementation and compile as reference-only assemblies. They are never distributed or loaded at runtime; installed game types resolve the component's references. `tools/verify_reference_contracts.py` checks the built component before packaging. Client updates may require an explicit reviewed contract/ABI update and live compatibility tests.

## Optional local development build

On Windows install Python 3.12 and a .NET SDK, then run from the source root:

```powershell
./tools/build_local_release.ps1
```

The script creates a virtual environment if needed, installs development dependencies, validates dependencies, provisions card metadata and OCR models, runs regression tests and a source privacy gate, compiles native components, builds the desktop application, assembles a clean payload and produces one downloadable EXE plus source ZIP and SHA-256 checksums under `local-releases/<version>/`. It audits the decompressed payload and embedded Python code before final verification. A failed privacy check stops the build.

It then verifies the actual single EXE from an otherwise empty directory with an isolated user-data folder and no Python on PATH. UI checks use a separate test desktop without switching the interactive desktop. The verifier checks payload hashes, product/default settings and packaged OCR dependencies without starting a game. Windows may ask for administrator approval for this verification step. A failed check stops finalization; reports are kept under `build-local-release/verification`.

For isolated layout checks, the verifier starts the downloadable EXE with `--desktop-check` using the native Windows startup desktop field, before the frozen runtime initializes. It never switches the interactive desktop or starts an automation Worker. Extraction and dependency checks also run through the downloadable launcher.

First build requires internet for build dependencies, card metadata and model weights. The resulting EXE includes Python, application dependencies, the three project native components and OCR model weights. End users do not need Python or a compiler; Hearthstone and its box recommendation source must still be installed separately.

## Component compilation versus packaging

The default component build uses the source contracts. To compare against a local installed client during integration maintenance, use the explicit development-only reference path:

```powershell
./tools/build_ui_reader.ps1 -Output ui-installed -UseInstalledGameReferences -GameManagedDir 'D:/Games/Hearthstone/Hearthstone_Data/Managed'
```

For Python/UI-only changes, matching precompiled project components can be reused:

```powershell
./tools/build_local_release.ps1 -ComponentsDir 'D:/BuildInputs/components'
```

That folder must contain the three project DLLs and `components-manifest.json` from a trusted earlier build. Source and binary hashes must match. If C# sources change, recompile them. No game installation is needed for this packaging-only route when matching components are supplied.

Optional local acceleration flags are `-UseExistingEnvironment`, `-ModelsDir <prepared-models>` and `-RuntimeBundle <previous-verified-desktop-bundle>`. They are not required for a fresh build. Reusing a runtime bundle rebuilds project Python code but reuses dependency binaries; revalidate dependencies when changing requirement versions.

## Runtime behavior

The downloadable EXE is a self-extracting launcher. The first run verifies and expands its embedded payload to a stable per-version/hash cache, then opens the application. Later launches reuse that cache. Configuration and statistics remain outside the payload, under `%LOCALAPPDATA%/EmberArk` for compatibility with existing data. Moving or replacing the downloaded EXE should not reset data.

No personal config, logs, databases, external MESSAGE DLLs, game assemblies or local diagnostics are included in the payload. It includes project/component and third-party notices. This inventory does not substitute for checking dependency redistribution terms before a public release.

## Validation and public release gate

Test the single EXE from an otherwise empty directory before publishing. Verify first launch, repeated launch, close/forced-close cleanup and retained configuration. Then verify casual gameplay, mulligan, targeted actions, end turn, match result and requeue. Test the component and OCR sources separately. Do not call click submission a confirmed live success.

Merge only after all required GitHub checks and maintainer review. The main workflow performs publication; do not publish local builds manually. Current candidates are unsigned and have not been verified in a complete game on a fresh second computer.

## File-level incremental updates (RC10+)

The build publishes `update-files.zip`, an exact copy of the privacy-audited runtime ZIP, and `update-manifest.json`. Each manifest entry identifies a canonical path, SHA-256, uncompressed size, ZIP compression method and byte range. The commit-bound release manifest pins the sizes and SHA-256 of both assets; workflow provenance covers them too. The client obtains the small index, compares local file hashes, copies matching runtime/model files into a separate version directory and requests only changed compressed members via strict HTTP 206 ranges. It never patches the active directory or hardlinks mutable files between installed versions. Disk space is still needed for a complete new runtime; this is a network download optimization, not shared writable storage.

Every reconstructed file is checked before an isolated GUI probe and staging. A malformed index, incorrect/missing range response, truncated/corrupt file or failed GUI probe automatically falls back to the verified single-EXE route. If that also fails, no new update is staged and the current controller stays in use. Automatic application still waits for normal match completion and exclusive controller handoff. Full-download launchers remain as a bootstrap bridge for old shortcuts; file-mode activation uses a separate pointer. RC8/RC9 require one full in-app upgrade to acquire this implementation.

Hosted Windows CI exercises selective transfer using the actual built runtime and models, checks an unchanged source directory, loads the reconstructed packaged OCR dependencies, and transfers the controller lease to the reconstructed frozen GUI on a separate desktop. Unit tests inject corrupt data, ignored range responses and GUI failure to verify full-package fallback. These checks do not start games or establish live gameplay behavior.

## Durable installed entry

RC12 adds a small, independently frozen launcher inside the audited runtime payload at `EmberArk/entry/HearthBeat-Bot.exe`. First full launch registers its verified payload without retaining a dependency on the downloaded installer. Normal GUI startup (including incremental handoff) maintains the stable per-user entry; Desktop/Start Menu shortcuts are created only on first installation or explicit repair, preserving user customizations during routine updates. Diagnostic previews do not touch the real shell. The entry follows activated file updates and registered full payloads, ignores staged-but-unapplied updates, validates runtime files, and reuses an existing controller through its normal show-request protocol. No registry autostart or scheduled task is installed.

The hosted Windows gate tests the actual full installer, actual small launcher, full and incremental activation, deletion of the isolated downloaded EXE, and repeated fixed-entry opening on a separate desktop. Shortcut files are redirected to an explicit verification directory. The release manifest cannot be finalized unless `stable_entry_checked` passes. Local diagnostics and source tests do not replace this hosted official-build gate.
