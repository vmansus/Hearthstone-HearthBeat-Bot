# Contributing

Use Windows and Python 3.12. Create `.venv`, install `requirements-dev.txt`, then run `python tools/fetch_cards.py` before tests. Run `python -m unittest discover -s tests`.

Changes to game actions must bind to the selected client, preserve uncertain-action confirmation, and keep the system mouse and foreground untouched. Tests should cover stale recommendations, entity changes, animations and failed acknowledgements. A simulated click is not evidence of a completed live action.

Include the affected version, sanitized error text, expected behavior and whether manual input was involved in bug reports. Remove account names, opponent identities, machine paths and tokens from logs. Do not submit game files, external DLLs or personal configuration.

Submit focused changes with validation results. Distinguish unit-tested behavior from live validation and document known limitations.
