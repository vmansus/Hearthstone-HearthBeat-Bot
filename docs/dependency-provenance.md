# Dependency provenance and distribution boundary

The source export includes project Python/C# source, tests and original interface artwork. It excludes external native libraries, installed game assemblies, generated DLLs, OCR model caches, cards.json, runtime logs and user settings.

Python dependencies are pinned in requirements.txt; packaging adds requirements-dev.txt. Resolution with existing installations ignored completed locally. The historical OpenCV distributions remain pinned to the same version; a local passing test suite and dependency resolution do not prove a clean installation on every machine.

HearthstoneJSON metadata is fetched with tools/fetch_cards.py. Game assemblies are read from the user's own installation only to compile the local InputBridge; they must not be copied into a source archive. Generated native component references match the AssemblyName values in the included csproj files.

The isolated-client path uses the included native source. Legacy MESSAGE dependencies are optional and excluded from the single EXE candidate. Game assemblies are also excluded. The candidate includes the project components, Python runtime/dependencies, OCR weights and available dependency license texts. See THIRD_PARTY_NOTICES.md for known source attribution. This is an experimental prerelease, not validated on a fresh second computer.
