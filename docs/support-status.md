# Experimental support status

Source preparation version: 0.3.0-rc7. Experimental prerelease; not a stable release.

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
