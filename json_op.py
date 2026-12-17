"""Compatibility entry points for the offline card metadata index."""
from src.card_catalog import data_root
from src.card_names import CardNameIndex

_index = CardNameIndex(data_root() / 'cards.json')


def read_json(re_download=False):
    """Read local metadata; refresh explicitly with tools/fetch_cards.py."""
    return _index.cards()


def query_json_dict(key):
    return _index.name(key)


JSON_DICT = read_json()
