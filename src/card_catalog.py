"""Local card metadata; no downloads or game input during statistics reads."""
import base64
from functools import lru_cache
import json
from pathlib import Path
import sys


def data_root():
    return Path(sys.executable).resolve().parent if getattr(sys,'frozen',False) else Path(__file__).resolve().parents[1]


@lru_cache(maxsize=2)
def hero_classes(path=None):
    path=Path(path) if path else data_root()/'cards.json'
    if not path.exists():return {}
    result={}
    for card in json.loads(path.read_text(encoding='utf8')):
        if card.get('type')=='HERO':
            result[card['id']]=card.get('cardClass','UNKNOWN')
            result[card.get('dbfId')]=card.get('cardClass','UNKNOWN')
    return result


def deck_metadata(code,cards=None):
    try:
        raw=base64.b64decode(code,validate=True)
        if len(raw)>32768 or not raw or raw[0]!=0:return ('UNKNOWN','unknown')
        offset=1
        def read():
            nonlocal offset
            value=0
            for shift in range(0,35,7):
                byte=raw[offset];offset+=1;value|=(byte&127)<<shift
                if byte<128:return value
            raise ValueError('Invalid varint')
        if read()!=1:return ('UNKNOWN','unknown')
        mode={1:'wild',2:'standard',3:'classic',4:'twist'}.get(read(),'unknown')
        if read()!=1:return ('UNKNOWN',mode)
        return ((cards if cards is not None else hero_classes()).get(read(),'UNKNOWN'),mode)
    except (ValueError,IndexError):return ('UNKNOWN','unknown')
