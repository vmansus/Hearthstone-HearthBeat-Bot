"""Protocol records parsed independently from application state and I/O."""
from dataclasses import dataclass
import re
from constants import constants as kind
from src.game_state.entity_reference import entity_identity

RESOLVED_PICK = 'Resolved Client Pick'
RESET_GAME = 'Reset Game Snapshot'
FULL_UPDATE = 'Update Full Entity'

# Public grouping contracts used by the lightweight match reader.
GAME_ENTITY_PATTERN = re.compile(r'\s*GameEntity EntityID=(\d+)')
PLAYER_PATTERN = re.compile(r'\s*Player EntityID=(\d+) PlayerID=(\d+).*')
PLAYER_ID_PATTERN = re.compile(r'PlayerID=(\d+), PlayerName=(.*)')
TAG_CHANGE_PATTERN = re.compile(r'\s*TAG_CHANGE Entity=(.*?) tag=(.*?) value=(.*?)\s*$')
_HEADER = re.compile(r'^D \d{2}:\d{2}:\d{2}\.\d{7} ([\w.]+)\(\)$')


@dataclass(frozen=True)
class PowerRecord:
    kind: str
    fields: dict


def _record(record_kind, **fields):
    return PowerRecord(record_kind, fields)


def _choice(logger, body):
    if logger == 'GameState.DebugPrintEntitiesChosen':
        entry = re.fullmatch(r'Entities\[0\]=.*?\bid=(\d+) zone=SETASIDE .*?\bcardId=(\w+) player=(\d+)\]', body)
        if entry:
            return _record(RESOLVED_PICK, entity=entry[1], card=entry[2], player=entry[3])
    if logger == 'GameState.DebugPrintEntityChoices':
        entry = re.fullmatch(r'Entities\[(\d+)\]=(.*)', body)
        if entry:
            owner = re.search(r'\bplayer=(\d+)\]$', entry[2])
            if not owner:
                return None
            card = re.search(r'\bcardId=([^\s\]]*)', entry[2])
            return _record(kind.LOG_LINE_GENERAL_CHOICE_ENTITY, choice_id=None,
                index=int(entry[1]), player=owner[1], entity_id=entity_identity(entry[2]),
                card_id=card[1] if card else '')
        identity = re.match(r'id=(\d+)\b', body)
        if identity and re.search(r'\bChoiceType=GENERAL(?:\s|$)', body):
            return _record(kind.LOG_LINE_GENERAL_CHOICE_START, choice_id=identity[1])
    elif logger == 'ChoiceCardMgr.WaitThenShowChoices':
        ready = re.fullmatch(r'id=(\d+) (?:WAIT(?: .*)?|BEGIN)', body)
        if ready:
            return _record(kind.LOG_LINE_GENERAL_CHOICE_READY, choice_id=ready[1])
    elif logger == 'GameState.SendChoices':
        answered = re.fullmatch(r'id=(\d+) ChoiceType=GENERAL', body)
        if answered:
            return _record(kind.LOG_LINE_GENERAL_CHOICE_RESOLVED, choice_id=answered[1])
    return None


def parse_power_record(raw):
    """Return one complete record, or None for unrelated/malformed log lines."""
    header, separator, body = raw.rstrip('\r\n').partition(' - ')
    prefix = _HEADER.fullmatch(header)
    if not separator or prefix is None:
        return None
    logger, body = prefix[1], body.strip()
    if logger not in ('GameState.DebugPrintGame', 'GameState.DebugPrintPower'):
        return _choice(logger, body)
    if body in ('CREATE_GAME', 'RESET_GAME', 'BLOCK_END'):
        return _record({'CREATE_GAME':kind.LOG_LINE_CREATE_GAME,
            'RESET_GAME':RESET_GAME, 'BLOCK_END':kind.LOG_LINE_BLOCK_END}[body])
    token = body.split(' ', 1)[0]
    if token == 'TAG_CHANGE':
        tag = TAG_CHANGE_PATTERN.fullmatch(body)
        if tag:
            return _record(kind.LOG_LINE_TAG_CHANGE, entity=entity_identity(tag[1]),
                tag=tag[2], value=tag[3])
    elif token.startswith('tag='):
        tag, found, value = body.partition(' value=')
        if found:
            return _record(kind.LOG_LINE_TAG, tag=tag[4:], value=value)
    elif token == 'GameEntity':
        entity = GAME_ENTITY_PATTERN.fullmatch(body)
        if entity:
            return _record(kind.LOG_LINE_GAME_ENTITY, entity=entity[1])
    elif token == 'Player':
        player = PLAYER_PATTERN.fullmatch(body)
        if player:
            return _record(kind.LOG_LINE_PLAYER_ENTITY, entity=player[1], player=player[2])
    elif token.startswith('PlayerID='):
        player = PLAYER_ID_PATTERN.fullmatch(body)
        if player:
            return _record(kind.LOG_LINE_PLAYER_ID, player=player[1], name=player[2])
    elif token in ('FULL_ENTITY', 'SHOW_ENTITY', 'CHANGE_ENTITY'):
        identity, found, card_id = body.partition(' CardID=')
        if not found:
            return None
        operations = {
            'FULL_ENTITY - Creating ID=':kind.LOG_LINE_FULL_ENTITY,
            'FULL_ENTITY - Updating ':FULL_UPDATE,
            'SHOW_ENTITY - Updating Entity=':kind.LOG_LINE_SHOW_ENTITY,
            'CHANGE_ENTITY - Updating Entity=':kind.LOG_LINE_CHANGE_ENTITY,
        }
        for marker, record_kind in operations.items():
            if identity.startswith(marker):
                entity = entity_identity(identity[len(marker):])
                return _record(record_kind, entity=entity, card=card_id)
    elif token == 'BLOCK_START':
        block = re.fullmatch(r'BLOCK_START BlockType=([A-Z_]+) Entity=(.*?) EffectCardId=.*', body)
        if block:
            extra = {}
            if block[1] in ("ATTACK", "PLAY"):
                target = re.search(r" Target=(.*?) SubOption=", body)
                if target:
                    ref = entity_identity(target[1])
                    if ref and ref.isdecimal() and ref != "0":
                        extra["target"] = ref
            return _record(kind.LOG_LINE_BLOCK_START, type=block[1], card=block[2], **extra)
    return None
