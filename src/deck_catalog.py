"""Read deck names and IDs from the selected client's Decks.log."""

from dataclasses import dataclass,replace
from pathlib import Path
import re
import unicodedata

from power_log import find_latest_session_dir


_NAME = re.compile(r"^I .*? ### (.+?)\s*$")
_ID = re.compile(r"^I .*? # Deck ID: (\d+)\s*$")


def normalize_deck_name(name):
    normalized = unicodedata.normalize("NFKC", name or "").casefold()
    return "".join(char for char in normalized if char.isalnum())


@dataclass(frozen=True)
class Deck:
    name: str
    deck_id: str
    code: str = ''
    hero_class: str = 'UNKNOWN'
    mode: str = 'unknown'


def parse_decks_log(text):
    from src.card_catalog import deck_metadata
    decks = []
    seen_ids = set()
    pending_name = None
    current_index = None
    for line in text.splitlines():
        match = _NAME.match(line)
        if match:
            pending_name = match.group(1)
            current_index = None
            continue
        match = _ID.match(line)
        if match and pending_name:
            deck_id = match.group(1)
            if deck_id not in seen_ids:
                decks.append(Deck(pending_name, deck_id))
                seen_ids.add(deck_id)
            current_index=next(i for i,deck in enumerate(decks) if deck.deck_id==deck_id)
            decks[current_index]=replace(decks[current_index],name=pending_name)
            pending_name = None
            continue
        if current_index is not None:
            content=re.sub(r'^I \S+\s+','',line).strip()
            if re.fullmatch(r'[A-Za-z0-9+/]{16,}={0,2}',content):
                hero,mode=deck_metadata(content)
                decks[current_index]=replace(decks[current_index],code=content,hero_class=hero,mode=mode)
                current_index=None
    return decks


def read_decks(log_root):
    session = find_latest_session_dir(Path(log_root))
    if session is None:
        return []
    path = session / "Decks.log"
    if not path.is_file():
        return []
    return parse_decks_log(path.read_text(encoding="utf8", errors="replace"))


def first_named_deck(decks, name):
    target = normalize_deck_name(name)
    return next((deck for deck in decks
                 if normalize_deck_name(deck.name) == target), None)
