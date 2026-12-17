"""Classify hand-target battlecries from local card targeting metadata."""
from functools import lru_cache
import json
import re
from src.card_catalog import data_root

_HAND_PROMPT=re.compile(r'(?:选择|使|提升)(?:一张)?(?:你(?:的)?)?手牌')
_OPPONENT_HAND_PROMPT=re.compile(r'选择(?:你(?:的)?)?(?:对手|敌方)(?:的)?(?:一张)?手牌')

def _plain(text):
 return re.sub(r'<[^>]+>','',text or '').replace('\n','')

@lru_cache(maxsize=1)
def hand_target_profiles():
 cards=json.loads((data_root()/'cards.json').read_text(encoding='utf8'))
 profiles={}
 for card in cards:
  if card.get('type') not in ('MINION','SPELL','HERO_POWER','LOCATION'):continue
  arrow=_plain(card.get('targetingArrowText'));text=_plain(card.get('text'))
  if _OPPONENT_HAND_PROMPT.search(arrow) or _OPPONENT_HAND_PROMPT.search(text):
   profiles[card['id']]='opponent_hand';continue
  # Do not classify bounce/copy effects merely because they mention a hand.
  prompt=arrow if _HAND_PROMPT.search(arrow) else text
  match=_HAND_PROMPT.search(prompt)
  if match is None:continue
  clause=re.split(r'[。；]',prompt[match.start():],maxsplit=1)[0]
  profiles[card['id']]='hand_or_board' if '战场' in clause else 'hand_only'
 return profiles

def hand_target_profile(card_id):
 return hand_target_profiles().get(card_id)
