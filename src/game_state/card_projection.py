"""Convert protocol tags using declarative per-card schemas."""
_COMMON = dict(zone_pos='ZONE_POSITION', current_cost='TAG_LAST_KNOWN_COST_IN_HAND', overload='OVERLOAD')
_COMBAT = dict(attack='ATK', damage='DAMAGE', exhausted='EXHAUSTED', frozen='FROZEN', cant_attack='CANT_ATTACK')
_TARGETING = dict(stealth='STEALTH', immune='IMMUNE', not_targeted_by_spell='CANT_BE_TARGETED_BY_SPELLS', not_targeted_by_power='CANT_BE_TARGETED_BY_HERO_POWERS')


def project_card(entity, state, identity, factories):
    schemas = {
        'SPELL': {},
        'MINION': dict(_COMBAT, **_TARGETING, max_health='HEALTH', taunt='TAUNT', divine_shield='DIVINE_SHIELD',
            windfury='WINDFURY', poisonous='POISONOUS', life_steal='LIFESTEAL', freeze='FREEZE', battlecry='BATTLECRY', spell_power='SPELLPOWER',
            charge='CHARGE', rush='RUSH', attackable_by_rush='ATTACKABLE_BY_RUSH', dormant='DORMANT',
            untouchable='UNTOUCHABLE', num_turns_in_play='NUM_TURNS_IN_PLAY', num_attacks_this_turn='NUM_ATTACKS_THIS_TURN'),
        'HERO': dict(_COMBAT, **_TARGETING, max_health='HEALTH', armor='ARMOR', num_attacks_this_turn='NUM_ATTACKS_THIS_TURN'),
        'WEAPON': dict(attack='ATK', durability='DURABILITY', damage='DAMAGE', windfury='WINDFURY'),
        'LOCATION': dict(max_health='HEALTH', damage='DAMAGE', action_cooldown='LOCATION_ACTION_COOLDOWN', exhausted='EXHAUSTED', just_played='JUST_PLAYED'),
        'HERO_POWER': dict(exhausted='EXHAUSTED'),
    }
    cardtype = entity.cardtype
    if cardtype not in factories or cardtype not in schemas:
        return None
    values = {field: int(entity.query_tag(tag)) for field, tag in (_COMMON | schemas[cardtype]).items()}
    if 'num_attacks_this_turn' in values:
        values['num_attacks_this_turn'] = max(0, values['num_attacks_this_turn'])
    return factories[cardtype](entity_id=identity, card_id=entity.card_id, zone=entity.zone,
        is_mine=state.is_my_entity(entity), **values)
