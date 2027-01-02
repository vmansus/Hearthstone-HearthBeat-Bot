"""Apply protocol records through a small, explicit state transition boundary."""
import re
from src.game_state.entity_reference import entity_identity
from constants import constants as k
from src.game_state.power_records import RESET_GAME, FULL_UPDATE, RESOLVED_PICK

_DEFAULT_NAMES = {'', 'YOURNAME#1234', 'ChangeThis#54321'}


def _named_player(state, reference, local_name):
    candidates = [player for player, name in state.player_names.items()
                  if name.casefold() == reference.casefold()]
    if len(candidates) == 1:
        return state.player_id_map_dict.get(candidates[0])
    if local_name not in _DEFAULT_NAMES and local_name and local_name in reference:
        return state.player_id_map_dict.get(state.my_player_id)
    return None


def apply_record(state, record, factories, local_name):
    """Return False when a record cannot yet be attached to a known entity."""
    event, data = record.line_type, record.info_dict
    if event == RESOLVED_PICK:
        if data['player'] == state.my_player_id:
            offers = getattr(state, "last_public_offers", ())
            if not any(eid == data["entity"] and card == data["card"] for eid, card in offers):
                offers = ()
            state.resolved_picks = [*getattr(state, 'resolved_picks', [])[-7:],
                (state.revision, state.game_num_turns_in_play, data['entity'], data['card'], offers)]
            state.last_public_offers = ()
    elif event == RESET_GAME:
        state.resolved_picks = []
        state.last_public_offers = ()
        state.attack_targets = {}
        state.original_plays = [x for x in getattr(state, 'original_plays', ())
                                if x[0] < state.game_num_turns_in_play]
        # Rewind invalidates the current turn, not the whole match.
        history = getattr(state, "card_plays", ())
        if history:
            state.card_plays = [p for p in history if p[0] < state.game_num_turns_in_play]
        state.begin_timeline_reset()
        state.public_moves = []
        state.move_positions = {}
    elif event == FULL_UPDATE:
        state.update_full_entity(data['entity'], data['card'])
    elif event == k.LOG_LINE_TAG and state._full_update_entity is not None:
        state.update_full_tag(data['tag'], data['value'])
    else:
        state._full_update_entity = state._full_update_id = None
        if state._resetting and event in (k.LOG_LINE_BLOCK_START, k.LOG_LINE_BLOCK_END):
            state._reset_depth += 1 if event == k.LOG_LINE_BLOCK_START else -1
            state._resetting = state._reset_depth != 0
        if event == k.LOG_LINE_CREATE_GAME:
            state.flush()
        elif event == k.LOG_LINE_BLOCK_START and data["type"] in ("ATTACK", "PLAY"):
            source = entity_identity(data["card"])
            actor = re.search(r"\bplayer=(\d+)", data["card"])
            if actor and source and source.isdecimal() and state.game_entity_id in state.entity_dict:
                if not hasattr(state, "public_moves"):
                    state.public_moves = []
                    state.move_positions = {}
                if data["type"] == "ATTACK":
                    target = state.entity_dict.get(data.get("target"))
                    if target and getattr(target, "tag_dict", {}).get("ZONE") == "PLAY":
                        tags = target.tag_dict
                        if tags.get("CARDTYPE") == "MINION" and getattr(target, "card_id", ""):
                            def stat(key):
                                value = str(tags.get(key, "0"))
                                return int(value) if value.isdecimal() else 0
                            state.attack_targets[state.revision] = dict(card=target.card_id,
                                health=stat("HEALTH"), attack=stat("ATK"), damage=stat("DAMAGE"),
                                position=stat("ZONE_POSITION"), taunt=stat("TAUNT"),
                                owner=tags.get("CONTROLLER"))
                    slot = re.search(r"\bzonePos=(\d+)", data["card"])
                    if slot and int(slot[1]) > 0:
                        state.move_positions[state.revision] = int(slot[1])
                state.public_moves.append((state.revision, state.game_num_turns_in_play,
                                           actor[1], data["type"], source, data.get("target", "")))
                if data["type"] == "PLAY":
                    # Snapshot the original identity before transforms or recycling.
                    cid = re.search(r"\bcardId=(\w+)", data["card"], re.I)
                    card = cid[1] if cid else getattr(state.entity_dict.get(source), "card_id", "")
                    if source in getattr(state, 'opening_deck', ()) and not any(
                            e[1] == source for e in state.original_plays):
                        state.original_plays.append((state.game_num_turns_in_play, source, actor[1], card))
                    if card:
                        if not hasattr(state, "card_plays"):
                            state.card_plays = []
                        state.card_plays.append((state.game_num_turns_in_play, actor[1], card))
                if len(state.public_moves) > 128:
                    for old in state.public_moves[:-128]:
                        state.move_positions.pop(old[0], None)
                        getattr(state, 'attack_targets', {}).pop(old[0], None)
                    del state.public_moves[:-128]
        elif event == k.LOG_LINE_GENERAL_CHOICE_START:
            state.clear_general_choice()
            state.general_choice_id = data['choice_id']
            state.last_public_offers = ()
        elif event == k.LOG_LINE_GENERAL_CHOICE_ENTITY:
            if state.general_choice_id is not None:
                owner = data['player']
                if state.general_choice_player not in (None, owner):
                    state.clear_general_choice()
                else:
                    state.general_choice_player = owner
                    index = data['index']
                    state.general_choice_indexes.add(index)
                    if owner == state.my_player_id and data.get("card_id") and index < 8:
                        state.last_public_offers = (*getattr(state, "last_public_offers", ())[-7:],
                                                    (data.get("entity_id"), data["card_id"]))
                    state.general_choice_cards[index] = dict(entity_id=data.get('entity_id'), card_id=data.get('card_id', ''))
        elif event in (k.LOG_LINE_GENERAL_CHOICE_READY, k.LOG_LINE_GENERAL_CHOICE_RESOLVED):
            if state.general_choice_id == data['choice_id']:
                if event == k.LOG_LINE_GENERAL_CHOICE_READY:
                    state.general_choice_ready = True
                else:
                    state.clear_general_choice()
        elif event in factories:
            identity = data['entity']
            entity = factories[event](data)
            state.current_update_id = identity
            if event == k.LOG_LINE_PLAYER_ENTITY:
                state.add_player_entity(identity, data['player'], entity)
            elif event == k.LOG_LINE_GAME_ENTITY:
                state.set_game_entity(identity, entity)
            else:
                state.add_entity(identity, entity)
        elif event in (k.LOG_LINE_SHOW_ENTITY, k.LOG_LINE_CHANGE_ENTITY):
            entity = state.entity_dict.get(data['entity'])
            if entity is None:
                return False
            # Opposing plays often begin with an empty cardId. Bind only the
            # original reveal, never a later transform or generated token.
            if event == k.LOG_LINE_SHOW_ENTITY and data['card']:
                for i, (turn, source, owner, cid) in enumerate(getattr(state, 'original_plays', ())):
                    if source == data['entity'] and not cid and turn == state.game_num_turns_in_play:
                        state.original_plays[i] = (turn, source, owner, data['card'])
                        state.card_plays.append((turn, owner, data['card']))
                        break
            entity.update_card_id(data['card'])
            state.current_update_id = data['entity']
        elif event == k.LOG_LINE_TAG_CHANGE:
            reference = data['entity']
            if reference == 'GameEntity':
                identity = state.game_entity_id
            elif isinstance(reference, str) and reference.isdigit():
                identity = reference
            elif isinstance(reference, str):
                identity = _named_player(state, reference, local_name)
                if identity not in state.player_id_map_dict.values():
                    return False
                if identity == state.my_entity_id:
                    state.my_name = reference
                elif identity == state.oppo_entity_id:
                    state.oppo_name = reference
            else:
                return False
            entity = state.entity_dict.get(identity)
            if entity is None:
                return False
            if data['tag'] in ('ZONE_POSITION', 'ZONE') and getattr(state, 'public_moves', ()):
                if entity.query_tag('ZONE') == 'PLAY':
                    position = entity.query_tag('ZONE_POSITION')
                    if str(position).isdecimal() and int(position) > 0:
                        for seq, _, _, kind, src, _ in reversed(state.public_moves):
                            if kind == 'PLAY' and src == identity:
                                state.move_positions.setdefault(seq, int(position))
                                break
            entity.set_tag(data['tag'], data['value'])
        elif event == k.LOG_LINE_TAG:
            entity = state.entity_dict.get(state.current_update_id)
            if entity is None:
                return False
            if (state.my_player_id == '0' and data['tag'] == 'CARDTYPE'
                    and data['value'] not in {'HERO', 'HERO_POWER', 'PLAYER', 'GAME'}
                    and 'CONTROLLER' in entity.tag_dict):
                state.my_player_id = entity.query_tag('CONTROLLER')
                state.sync_opponent_identity()
            entity.set_tag(data['tag'], data['value'])
            if (data['tag']=='ZONE' and data['value']=='DECK' and hasattr(state, 'opening_deck')
                    and state.game_entity_id in state.entity_dict and state.game_num_turns_in_play==0):
                state.opening_deck.add(str(state.current_update_id))
        elif event == k.LOG_LINE_PLAYER_ID:
            player, name = data['player'], data['name']
            state.player_names[player] = name
            local = None
            if local_name not in _DEFAULT_NAMES and name.casefold() == local_name.casefold():
                local = player
            elif len(state.player_names) == 2:
                identified = [identity for identity, value in state.player_names.items()
                              if value and not value.casefold().startswith('unknown ')]
                if len(identified) == 1:
                    local = identified[0]
            if local is not None:
                state.my_player_id = local
                state.sync_opponent_identity()
    state.revision += 1
    return True
