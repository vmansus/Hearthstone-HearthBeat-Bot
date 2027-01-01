"""Project public game state into model candidates and adapt the chosen action."""

import time
from dataclasses import replace
from pathlib import Path

from src.box_component_data import BoxComponentReader, ComponentFrame, action_text
from src.model_service import Policy as Engine

LAB = Path(__file__).resolve().parents[1] / ".local-lab" / "HearthMagician"


class Policy(Engine):
    def __init__(self):
        super().__init__(LAB)


def project(s, ui):
    """Subset of AutoStone features from StrategyState and matching public UI options."""
    mulligan = ui.get("phase") == "mulligan"
    if (
        s.is_end
        or ui.get("game_busy")
        or (not mulligan and (not s.is_my_turn or ui.get("option_id") is None))
    ):
        raise ValueError("no active decision")
    if not mulligan and (ui.get("choice") or {}).get("shown"):
        raise ValueError("no active decision")
    if ui.get("target_mode") or ui.get("selected_source") not in (
        None,
        "",
        0,
        "0",
        -1,
        "-1",
    ):
        raise ValueError("interaction in progress")
    opts = [o for o in ui.get("options", []) if o.get("error") == "NONE"]
    ready = {str(o["entity_id"]) for o in opts}
    hand = sorted(s.my_hand_cards, key=lambda c: c.zone_pos)
    boards = [
        sorted(side, key=lambda c: c.zone_pos)
        for side in (s.my_minions + s.my_locations, s.oppo_minions + s.oppo_locations)
    ]
    tokens, entities = [], {}
    dense = [0.0] * 128
    dense[:2] = [1, min(30, s.game_num_turns_in_play) / 10]
    dense[16:20] = [
        len(hand),
        s.oppo_hand_card_num,
        sum(c.current_cost for c in hand) / 10,
        s.my_total_mana / 5,
    ]

    def add(c, zone, slot, attrs):
        key = str(c.entity_id)
        if not c.card_id or key in entities:
            raise ValueError("missing or ambiguous entity")
        # Upstream action pointers start at one. Token slots start at zero.
        entities[key] = (len(tokens) + 1, c, zone)
        tokens.append({"CardId": c.card_id, "Zone": zone, "Slot": slot, "Attrs": attrs})

    for i, hero in enumerate((s.my_hero, s.oppo_hero)):
        a = [0.0] * 56
        a[:7] = [
            (hero.health - hero.armor) / 10,
            hero.armor / 10,
            hero.max_health / 10,
            hero.attack / 10,
            int(hero.frozen),
            int(hero.immune),
            int(str(hero.entity_id) in ready),
        ]
        a[14] = dense[16 + i] / 10
        a[28] = dense[2 + i] = hero.health / 10
        dense[4 + i] = max(0, 12 - hero.health) / 10
        if not i:
            a[11:13] = [s.my_last_mana / 10, s.my_total_mana / 10]
            dense[103] = a[6]
            if s.my_hero_power:
                a[9] = s.my_hero_power.current_cost / 10
                dense[104] = a[10] = int(str(s.my_hero_power.entity_id) in ready)
        add(hero, i + 1, 0, a)
    if s.my_hero_power:
        entities[str(s.my_hero_power.entity_id)] = (-1, s.my_hero_power, 6)
    for zone, cards in enumerate([hand, *boards], 3):
        for slot, c in enumerate(cards):
            if c.zone_pos != slot + 1:
                raise ValueError("incomplete slot list")
            a = [0.0] * 56
            atk, hp = getattr(c, "attack", 0), getattr(c, "health", 0)
            if zone == 3:
                a[0], a[2], a[9] = (
                    c.current_cost / 10,
                    int(str(c.entity_id) in ready),
                    slot / 10,
                )
                a[10:12] = [atk / 10, hp / 10]
                a[13:18] = [
                    int(c.cardtype == k)
                    for k in ("MINION", "SPELL", "WEAPON", "LOCATION", "HERO")
                ]
            else:
                a[:2] = [atk / 10, hp / 10]
                i = zone - 4
                dense[6 + i] += 1
                dense[8 + i] += atk / 5
                dense[10 + i] += hp / 5
                dense[12 + i] += hp / 5 if getattr(c, "taunt", False) else 0
                dense[14 + i] += int(getattr(c, "divine_shield", False))
            add(c, zone, slot, a)
    actions, recommendations = [], []

    def ref(c):
        return {"cardId": c.card_id, "entityId": c.entity_id, "position": c.zone_pos}

    if mulligan:
        # HearthBeat sees four offered cards followed by a potentially cosmetic Coin.
        offered = (
            hand[:4] if len(hand) == 5 else [c for c in hand if c.card_id != "GAME_005"]
        )
        if len(offered) not in (3, 4):
            raise ValueError("incomplete opening hand")
        for c in offered:
            index, _, _ = entities[str(c.entity_id)]
            actions.append(
                [
                    {
                        "ActionType": 11,
                        "SourceTokenIdx": index,
                        "TargetTokenIdx": -1,
                        "SourceCardId": c.card_id,
                        "TargetCardId": None,
                        "Position": -1,
                        "ChooseOne": choice,
                        "HasTarget": False,
                        "TargetIsOwnHero": False,
                        "TargetIsEnemyHero": False,
                        "IsMinionPlayWithBoard": False,
                    }
                    for choice in (0, 1)
                ]
            )
            recommendations.append(ref(c))
        return {
            "Dense128": dense,
            "Tokens": tokens,
            "OwnDeck": ui.get("known_deck", []),
            "OppPlayed": [],
        }, list(zip(actions, recommendations))
    for o in opts:
        if o.get("type") not in (
            "POWER",
            "ATTACK",
            "END_TURN",
            "TRADE",
            "PREPARE",
            "OLD_GOD",
        ):
            raise ValueError("unsupported option type")
        if o.get("subs") or o.get("keyword") not in (None, "", "NONE", "INVALID", "0"):
            raise ValueError("unsupported special option")
        if o["type"] == "END_TURN":
            typ, name, idx, card = 5, "end_turn", -1, None
        else:
            idx, card, zone = entities[str(o["entity_id"])]
            if o["type"] in ("TRADE", "PREPARE", "OLD_GOD"):
                expected, typ, name = {
                    "TRADE": (3, 7, "trade"),
                    "PREPARE": (3, 9, "prepare"),
                    "OLD_GOD": (4, 6, "common_action"),
                }[o["type"]]
                if zone != expected:
                    raise ValueError("wrong mechanic source")
            elif zone == 3:
                typ, name = (
                    0,
                    "play_"
                    + (
                        "special" if card.cardtype == "SPELL" else card.cardtype.lower()
                    ),
                )
            elif zone == 4 and card.cardtype == "MINION" and o["type"] == "ATTACK":
                typ, name = 1, "minion_attack"
            elif zone == 1 and o["type"] == "ATTACK":
                typ, name = 2, "hero_attack"
            elif zone == 4 and card.cardtype == "LOCATION" and o["type"] == "POWER":
                typ, name = 8, "location_power"
            elif zone == 6:
                typ, name = 3, "hero_skill"
            else:
                raise ValueError("unsupported source")
        if typ in (1, 2) and not o["targets"]:
            raise ValueError("attack without target")
        for target in o["targets"] or [None]:
            dst, obj, side = (
                entities[str(target)] if target is not None else (-1, None, None)
            )
            rec = {"actionName": name}
            if card:
                rec["card"] = ref(card)
            if o.get("sub_card"):
                rec["subOption"] = o["sub_card"]
            if obj:
                key = {
                    1: "target-hero",
                    2: "opp-target-hero",
                    4: "target",
                    5: "opp-target",
                }[side]
                rec[key] = ref(obj)
            recommendations.append(rec)
            actions.append(
                {
                    "ActionType": typ,
                    "SourceTokenIdx": idx,
                    "TargetTokenIdx": dst,
                    "SourceCardId": card.card_id if card else None,
                    "TargetCardId": obj.card_id
                    if obj
                    else (o.get("sub_card") or {}).get("cardId"),
                    "Position": -1,
                    "ChooseOne": o.get("branch", 0),
                    "HasTarget": obj is not None,
                    "TargetIsOwnHero": side == 1,
                    "TargetIsEnemyHero": side == 2,
                    "IsMinionPlayWithBoard": name == "play_minion" and bool(boards[0]),
                }
            )
    if not actions:
        raise ValueError("no supported options")
    return {
        "State": {
            "Dense128": dense,
            "Tokens": tokens,
            "OwnDeck": ui.get("known_deck", []),
            "OppPlayed": ui.get("opponent_played", []),
        },
        "Actions": actions,
    }, recommendations


def decide(source, *, box_frame=None, state=None, ui=None, policy=None):
    reader = BoxComponentReader()
    if source == "box":
        return reader.read_frame(box_frame, None)
    if source != "hearthmagician":
        raise ValueError(source)
    sample, actions = project(state, ui)
    if ui.get("phase") == "mulligan":
        swap, forced = [], set()
        for choices, card in actions:
            cid = card["cardId"]
            if cid in ("TLC_460", "TLC_817") and cid not in forced:
                forced.add(cid)
                selected = 0
            else:
                selected = policy.choose({"State": sample, "Actions": choices})
            if selected not in (0, 1):
                raise ValueError("invalid mulligan")
            sample["Tokens"][choices[0]["SourceTokenIdx"] - 1]["Attrs"][
                36 + selected
            ] = 1
            if selected:
                swap.append(card)
        result = {"actionName": "replace", "card": swap}
    else:
        pick = policy.choose(sample)
        if not 0 <= pick < len(actions):
            raise ValueError("invalid action")
        result = actions[pick]
    payload = {"status": 2, "data": [result], "optionId": ui.get("option_id")}
    frame = ComponentFrame(
        str(ui.get("option_id", "mulligan")),
        time.time(),
        None,
        "",
        "",
        action_text(payload),
        payload,
    )
    return replace(
        reader.read_frame(frame, None),
        backend="hearthmagician",
        preprocessing="partial_state",
    )
