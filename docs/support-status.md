# Experimental support status

RC14 reconciles the bound native scene before lobby mode/deck validation. A running match or matchmaking popup can no longer remain in a lobby-only confirmation loop. GAMEPLAY with unavailable mulligan metadata resolves through the log-backed card phase instead of falling through to pixel classification; that phase dispatches active turns or completed games appropriately. Two non-blocking samples of an affected Worker identified the lobby-confirmation loop while the client was in GAMEPLAY and its game log had reached FINAL_GAMEOVER. Regression coverage verifies phase recovery without replaying matchmaking, preserves lobby mode checks, and bypasses board pixels when the native scene is known. No client-loaded assembly or input implementation changed; live recovery with the new frozen build remains to be verified.

RC13 removes JIT-compiled `Update` subscriptions from UI, session, rank and isolated-input transport. It uses Mono's native invocation boundary, restricted to the owning thread of the bound Unity window. Bootstrap thread attachment is released in a finally block, including missing-assembly failures. Expired requests are removed rather than executed late; timeouts retain their transport, while disconnected sessions are discarded without replaying the request. A previously failing replacement client returned `HUB` with this transport, followed by 20 successful startup reads, a read-only UI snapshot and rank reads. No gameplay input was sent. The prior crash stack involved Mono managed-stack walking; the JIT subscriptions are a plausible contributor, not a proven root cause. This release removes that risk and verifies state recovery, but does not establish crash-free gameplay or full-match input compatibility. JavaScript queue/affinity/expiry/reentrancy checks execute under Node in hosted CI; local test runs without Node skip those checks.

Source preparation version: 0.3.0-rc14. Experimental prerelease; not a stable release.

RC9 makes natural emote limits/intervals configurable (default five sends per game, at least 30 seconds apart) and adds opt-in opponent replies, with a selected or matching emote and configurable delay. Replies use read-only opponent timer observations, ignore initial history and automatic speech, deduplicate repeated snapshots, and share the natural-emote budget. Our actions retain priority; replies only send during safe opponent turns and expire after 30 seconds. Missing observations are skipped. Native extraction and scheduler behavior have isolated regression coverage, not full live-match validation. Startup/end emotes are configured separately and do not consume this budget.

RC8 adds opt-in automatic in-app updates from this repository's GitHub Releases. Release metadata and SHA-256 checks bind the downloaded full EXE to its workflow manifest; staging and an isolated GUI probe finish before requesting a match-boundary Worker stop. A controller handoff resumes only the original client and preserves manual-stop and schedule-cutoff intent. An older RC8-or-later launcher follows a verified installed update. RC6 and earlier need one manual upgrade to obtain the updater. This is full-package background updating, not delta patching or in-turn code replacement. Update boundary behavior has isolated regression coverage; a new full-game version-to-version live update has not yet been verified. GitHub/TLS and the project's release account are trusted; hash checks are not Authenticode signatures.

RC7 drains consecutive post-game reward scrolls, including quest rewards without the track-only flag, pooled views and outgoing/entering animation overlap. A close acknowledges one page; the result flow waits for the queue to clear before requeueing. Choice rewards and ambiguous ready views remain blocked, and unchanged reward pages still time out. The actual adapter has isolated fake-client coverage; consecutive live 50-gold rewards have not yet been reproduced with this build.

RC6 uses the release ID returned by GitHub draft creation instead of relying on an immediately updated tag/list index. Asset uploads and final digest checks stay bound to that ID; eventual inventory reads are retried before publication. Runtime action logic is unchanged.

RC5 introduces protected PR gates, pinned hosted build workflows, source-only native reference contracts with ABI verification, and automatic main-commit-bound GitHub Releases. Runtime action logic is unchanged. The reference build has metadata compatibility checks; this is not evidence of a new full-game live test.

RC4 keeps winrate observation independent of turn ownership, defers explicitly unavailable concession menus without spending input attempts (bounded to 15 seconds), and starts current-match identity readers at the latest game. No-input synchronization guards are debug-level; a repeated guard lasting five seconds is warned at most every ten seconds. Unknown execution failures remain errors. These changes have regression coverage, not a new full-match live validation.

RC3 removes builder paths from bundled bytecode/debug metadata, adds a publication privacy gate, replaces the original boat icon with an original flame/pulse mark, and measures the sidebar title width to avoid clipping with the English brand name.

RC2 starts the live state reader at the latest complete game header instead of replaying the whole session log. A local 583 MB session required about 26 ms to locate and read the latest game; this measures log reading only, not total application startup. Historical statistics keep their full-history reader. An already completed game adopted at startup is not reported as a newly observed victory.

| Area | Validation boundary |
| --- | --- |
| Constructed mode | Standard ranked, wild ranked and casual selection exist; selection is checked before queueing |
| Recommendations | Component JSON and optional OCR paths; component interfaces may change with box updates |
| Gameplay | Mulligan, ordinary play/attack, choices and special actions have regression coverage; combinations are not exhaustively tested |
| Locations | Targeted and untargeted activation use staged confirmation; recent bounded-retry repair needs new live validation |
| Requeue | Timeout containment has regression coverage; repeated-timeout live recovery still needs validation |
| Battlegrounds | Removed from selectable modes and supported launch paths |
| Statistics/scheduling | Local SQLite, match-end results, client rank cache, configurable daily window |

The source-preparation refactor replaces protocol record parsing, event reduction, card views/projection and offline card-name lookup behind compatibility adapters. Entity storage and the main automation coordinator still require further architectural work. Do not describe this candidate as a completed independent replacement of every legacy module.

Card metadata is downloaded explicitly during setup. Unknown card names use placeholders; runtime name lookup does not perform network downloads.
