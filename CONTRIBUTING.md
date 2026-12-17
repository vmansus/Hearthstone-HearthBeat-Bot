# Contributing

GitHub `main` is authoritative. Create a branch such as `codex/sidebar-layout`, `fix/concede-menu` or `ci/release-build`. Open a draft PR early; direct pushes, force pushes and deletion of main are prohibited, including for administrators.

Use Conventional Commits: `fix(ui): preserve the full sidebar title`, `feat(stats): add deck totals`, `ci: verify the release artifact`. New commit subjects and the PR title are checked. Increase `PRODUCT_VERSION` in every PR; merging main automatically builds and releases that version. Versions are `X.Y.Z` or `X.Y.Z-rcN`, `-alphaN`, `-betaN`, and must increase.

Wait for `policy`, `windows-tests` and `windows-build`, resolve review conversations, then merge manually using squash. The PR title becomes the main commit title. Auto-merge and other merge strategies are disabled. There is currently one maintainer, so an independent approval is not yet required; all other gates still apply. Add one required independent approval when another maintainer joins.

Official EXEs are produced and published by GitHub Actions only. Do not attach a local EXE, replace an existing Release asset or retag an existing version. Forks can use Actions → CI and Release → Run workflow for a verified build artifact without publishing. See [docs/RELEASING.md](docs/RELEASING.md) and [AGENTS.md](AGENTS.md).

Use Windows and Python 3.12. Create `.venv`, install `requirements-dev.txt`, then run `python tools/fetch_cards.py` before tests. Run `python -m unittest discover -s tests`.

Changes to game actions must bind to the selected client, preserve uncertain-action confirmation, and keep the system mouse and foreground untouched. Tests should cover stale recommendations, entity changes, animations and failed acknowledgements. A simulated click is not evidence of a completed live action.

Include the affected version, sanitized error text, expected behavior and whether manual input was involved in bug reports. Remove account names, opponent identities, machine paths and tokens from logs. Do not submit game files, external DLLs or personal configuration.

Submit focused changes with validation results. Distinguish unit-tested behavior from live validation and document known limitations.
