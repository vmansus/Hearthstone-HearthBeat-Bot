# Local release pipeline

This pipeline never creates a GitHub Release, pushes a tag or publishes a repository. The default output is local only. The self-hosted workflow is manual-only and uploads a workflow artifact only when its explicit upload option is selected. Do not run untrusted pull-request code on the self-hosted runner.

## One-command build

On Windows install Python 3.12 and a .NET SDK, then run from the source root:

```powershell
./tools/build_local_release.ps1
```

The script creates a virtual environment if needed, installs development dependencies, validates dependencies, provisions card metadata and OCR models, runs regression tests and a source privacy gate, compiles native components, builds the desktop application, assembles a clean payload and produces one downloadable EXE plus source ZIP and SHA-256 checksums under `local-releases/<version>/`. It audits the decompressed payload and embedded Python code before final verification. A failed privacy check stops the build.

It then verifies the actual single EXE from an otherwise empty directory with an isolated user-data folder and no Python on PATH. UI checks use a separate test desktop without switching the interactive desktop. The verifier checks payload hashes, product/default settings and packaged OCR dependencies without starting a game. Windows may ask for administrator approval for this verification step. A failed check stops finalization; reports are kept under `build-local-release/verification`.

For isolated layout checks, the verifier starts the downloadable EXE with `--desktop-check` using the native Windows startup desktop field, before the frozen runtime initializes. It never switches the interactive desktop or starts an automation Worker. Extraction and dependency checks also run through the downloadable launcher.

First build requires internet for build dependencies, card metadata and model weights. The resulting EXE includes Python, application dependencies, the three project native components and OCR model weights. End users do not need Python or a compiler; Hearthstone and its box recommendation source must still be installed separately.

## Component compilation versus packaging

The InputBridge C# source implements types defined by the game, so compiling it needs reference assemblies from a local installed client. Compilation does not run the game and does not bundle its assemblies. The path can be overridden:

```powershell
./tools/build_local_release.ps1 -GameManagedDir 'D:/Games/Hearthstone/Hearthstone_Data/Managed'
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

Only after local testing and provenance review should a maintainer create a public repository/tag and Release. The scripts contain no automatic public publishing step. Current candidates are unsigned and have not been verified on a fresh second computer.
