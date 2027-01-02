"""Translate public card identities and legal targets, never model features."""

import base64
import json
import logging
import time
from functools import lru_cache

from src.card_catalog import data_root, hero_classes
from src.deck_catalog import first_named_deck, read_decks


@lru_cache(maxsize=1)
def hero_defaults():
    # Only cosmetic portraits. Hero cards and powers can alter gameplay.
    path = data_root() / "cards.json"
    if not path.is_file():
        return {}, {}
    portraits = [
        c
        for c in json.loads(path.read_text(encoding="utf8"))
        if c.get("type") == "HERO"
        and c.get("set") == "HERO_SKINS"
        and c.get("cardClass")
        and c.get("dbfId")
    ]
    defaults = {
        c["cardClass"]: c
        for c in portraits
        if c["id"].startswith("HERO_") and len(c["id"]) == 7 and c["id"][5:].isdigit()
    }
    return (
        {k: c["dbfId"] for k, c in defaults.items()},
        {
            c["id"]: defaults[c["cardClass"]]["id"]
            for c in portraits
            if c["cardClass"] in defaults
        },
    )


def default_hero_code(code, hero_class):
    """Replace only the hero field, keeping the deck and sideboards intact."""
    raw = base64.b64decode(code, validate=True)
    header = bytes((0, 1, 2, 1))
    if not raw.startswith(header):
        raise ValueError("本地 AI 需要单英雄标准套牌")
    default = hero_defaults()[0].get(hero_class)
    if not default:
        raise ValueError("本地 AI 无法识别套牌职业，请更新卡牌数据")
    for end in range(len(header), min(len(raw), len(header) + 5)):
        if raw[end] < 128:
            break
    else:
        raise ValueError("套牌英雄编号不完整")
    buf = bytearray(header)
    while default >= 128:
        buf.append(128 | (default & 127))
        default >>= 7
    buf.append(default)
    return base64.b64encode(buf + raw[end + 1 :]).decode("ascii")


@lru_cache(maxsize=1)
def coin_ids():
    path = data_root() / "cards.json"
    if not path.is_file():
        return frozenset()
    catalog = json.loads(path.read_text(encoding="utf8"))
    base = next((c for c in catalog if c.get("id") == "GAME_005"), None)
    if not base or not base.get("name") or not base.get("text"):
        return frozenset()
    return frozenset(
        c["id"]
        for c in catalog
        if "_COIN" in c.get("id", "")
        and all(c.get(k) == base.get(k) for k in ("name", "text", "type", "cost"))
    )


JADE_IDS = {f"JAIL_504tt{n}": f"CFM_712_t{n}" for n in ("01", "04", "07", "20")}


def model_id(card_id):
    if card_id in ("CS2_101t2", "CS2_101t4", "CS2_101t7"):
        return "CS2_101t"  # Silver Hand Recruit cosmetic variant
    if card_id and card_id.startswith("HERO_"):
        return hero_defaults()[1].get(card_id, card_id)
    if card_id and "_COIN" in card_id and card_id in coin_ids():
        return "GAME_005"
    return JADE_IDS.get(card_id, card_id)


def model_events(state):
    return [
        dict(e, card=model_id(e["card"])) if e.get("card") else e
        for e in getattr(state, "public_moves", [])
    ]


TAG_FIELDS = {
    "windfury": "WINDFURY",
    "rush": "RUSH",
    "charge": "CHARGE",
    "poisonous": "POISONOUS",
    "life_steal": "LIFESTEAL",
    "dormant": "DORMANT",
    "immune": "IMMUNE",
    "cant_attack": "CANT_ATTACK",
    "untouchable": "UNTOUCHABLE",
    "not_targeted_by_spell": "CANT_BE_TARGETED_BY_SPELLS",
    "not_targeted_by_power": "CANT_BE_TARGETED_BY_HERO_POWERS",
    "action_cooldown": "LOCATION_ACTION_COOLDOWN",
}


def piece(c, visible=None):
    if c is None:
        return None

    def value(k, default=0):
        return int(getattr(c, k, default) or 0)

    visible = visible or {}
    if visible.get("card_id") and c.card_id != visible["card_id"]:
        raise ValueError("client card changed")
    tags = {
        tag: value(field)
        for field, tag in TAG_FIELDS.items()
        if hasattr(c, field) and (field != "life_steal" or value(field))
    }
    for key in ("prepared", "preparing"):
        if visible.get(key) is not None:
            tags[key.upper()] = int(visible[key])
    used = visible.get("abilities_used") if visible.get("old_god") else None
    return {
        "used": used,
        "tags": tags,
        "id": str(c.entity_id),
        "card": model_id(c.card_id),
        "cost": int(visible["cost"])
        if visible.get("cost") is not None
        else value("current_cost"),
        "attack": value("attack"),
        "maxHp": value("max_health", value("durability")),
        "damage": value(
            "damage",
            max(
                0,
                value("max_health")
                + value("armor")
                - value("health", value("max_health") + value("armor")),
            ),
        ),
        "armor": value("armor"),
        "exhausted": bool(value("exhausted")),
        "turns": value("num_turns_in_play", 1),
        "attacks": value("num_attacks_this_turn"),
        "frozen": value("frozen"),
        "taunt": value("taunt"),
        "shield": value("divine_shield"),
        "stealth": value("stealth"),
    }


def ref(c):
    return {"entityId": c.entity_id, "cardId": c.card_id, "position": c.zone_pos}


def side(state, prefix, visible):
    def field(name, default=None):
        return getattr(state, prefix + "_" + name, default)

    board = sorted(field("minions") + field("locations"), key=lambda x: x.zone_pos)
    if any(c.zone_pos != i for i, c in enumerate(board, 1)):
        raise ValueError("incomplete board")
    return {
        "progress": getattr(state, "player_progress", {}).get(prefix, {}),
        "hero": piece(field("hero")),
        "power": piece(
            field("hero_power"),
            visible.get(str(getattr(field("hero_power"), "entity_id", ""))),
        ),
        "weapon": piece(field("weapon")),
        "board": [piece(c, visible.get(str(c.entity_id))) for c in board],
        "dead": [
            model_id(x.card_id)
            for x in field("graveyard", [])
            if x.cardtype == "MINION"
        ],
    }


def candidates(state, ui):
    cards = {}
    for zone, group in [
        ("hand", state.my_hand_cards),
        ("target", state.my_minions + state.my_locations),
        ("opp-target", state.oppo_minions + state.oppo_locations),
        ("target-hero", [state.my_hero]),
        ("opp-target-hero", [state.oppo_hero]),
        ("power", [state.my_hero_power]),
    ]:
        for card in group:
            if card:
                if str(card.entity_id) in cards:
                    raise ValueError("duplicate entity")
                cards[str(card.entity_id)] = (zone, card)
    moves = {}
    for o in ui["options"]:
        typ = o["type"]
        if typ == "END_TURN":
            moves["end", "", "", ""] = {"actionName": "end_turn"}
            continue
        src = str(o["entity_id"])
        zone, card = cards[src]
        if typ == "ATTACK":
            kind, name = (
                "attack",
                "hero_attack" if zone == "target-hero" else "minion_attack",
            )
        elif typ in ("TRADE", "PREPARE", "FORGE"):
            kind = name = typ.lower()
        elif typ == "OLD_GOD":
            kind, name = "activate", "common_action"
        elif zone == "hand":
            kind, name = (
                "play",
                "play_"
                + ("special" if card.cardtype == "SPELL" else card.cardtype.lower()),
            )
        elif zone == "power":
            kind, name = "power", "hero_skill"
        elif card.cardtype == "LOCATION":
            kind, name = "activate", "location_power"
        else:
            raise ValueError("unsupported source")
        for target in o["targets"] or [None]:
            action = {"actionName": name, "card": ref(card)}
            if o.get("sub_card"):
                action["subOption"] = o["sub_card"]
            if target is not None:
                key, obj = cards[str(target)]
                if key == "hand" and kind == "play" and str(target) != src:
                    action["target"] = dict(ref(obj), zone="HAND")
                elif key not in (
                    "target",
                    "opp-target",
                    "target-hero",
                    "opp-target-hero",
                ):
                    raise ValueError("invalid target")
                else:
                    action[key] = ref(obj)
            move = (
                kind,
                src,
                str(target) if target is not None else "",
                (o.get("sub_card") or {}).get("cardId", ""),
            )
            if move in moves and moves[move] != action:
                raise ValueError("ambiguous legal action")
            moves[move] = action
    if not moves:
        raise ValueError("no legal options")
    return moves


FIELDS = ("kind", "source", "target", "choose")


def native_decide(engine, state, ui, deck, enemy_class, match=None):
    observe = ui.get("phase") == "observe"
    mull = ui.get("phase") == "mulligan"
    choice = ui.get("choice") or {}
    hand = sorted(state.my_hand_cards, key=lambda c: c.zone_pos)
    if mull:
        hand = (
            hand[:4]
            if len(hand) == 5
            else [c for c in hand if model_id(c.card_id) != "GAME_005"]
        )
        if len(hand) not in (3, 4):
            raise ValueError("incomplete opening hand")
    if any(c.zone_pos != i for i, c in enumerate(hand, 1)):
        raise ValueError("hand has moved")
    offers = {}
    if choice.get("shown") and not mull:
        if choice.get("count_max") not in (None, 1):
            raise ValueError("multi-select requires extra choice state")
        for c in choice.get("cards", []):
            if c.get("active") is False:
                continue
            if not c.get("card_id") or c.get("choice_ready") is False:
                raise ValueError("choice not ready")
            offers[str(c["entity_id"])] = {
                "entityId": c["entity_id"],
                "cardId": c["card_id"],
            }
        if not offers:
            raise ValueError("empty choice")
    moves = {} if observe or mull or offers else candidates(state, ui)
    visible = {
        str(c["entity_id"]): c
        for group in ("hand", "board", "enemy_board")
        for c in ui.get(group, [])
        if c and c.get("entity_id") is not None
    }
    if ui.get("power") and ui["power"].get("entity_id") is not None:
        visible[str(ui["power"]["entity_id"])] = ui["power"]
    own = side(state, "my", visible)
    # A granted Rush can leave EXHAUSTED=1 in Power.log. Only reconcile the
    # simulation copy for an attacker with a live, legal enemy minion target.
    defenders = {str(c.entity_id) for c in state.oppo_minions}
    ready = {
        source
        for kind, source, target, _ in moves
        if kind == "attack" and target in defenders
    }
    for unit in own["board"]:
        if (
            unit["id"] in ready
            and unit["tags"].get("RUSH")
            and not unit["frozen"]
            and not unit["tags"].get("CANT_ATTACK")
        ):
            unit["exhausted"] = False
    spent = [model_id(c.card_id) for c in getattr(state, "my_graveyard", [])] + [
        c["card"] for c in own["board"]
    ]
    if own["weapon"]:
        spent.append(own["weapon"]["card"])
    request = {
        "observe": observe,
        "timeline": getattr(state, "timeline_generation", 0),
        "events": model_events(state),
        "plays": [{"turn": t, "mine": mine, "card": model_id(cid)}
                  for t, mine, cid in getattr(state, "card_plays", ())],
        "enemyOriginals": [model_id(cid) for cid in getattr(state, "enemy_originals", ())],
        "picks": [dict(seq=seq, turn=turn, id=eid, card=model_id(cid),
                       gift=getattr(state, "choice_gifts", {}).get(eid),
                       pool=[model_id(card) for _, card in pool])
                  for seq, turn, eid, cid, pool in getattr(state, "resolved_picks", ())],
        "chefQuest": getattr(state, "chef_quest", None),
        "choiceId": str(choice.get("id")) if offers else None,
        "matchId": str(match) if match is not None else None,
        "optionId": str(ui["option_id"]) if ui.get("option_id") is not None else None,
        "deck": deck,
        "opponentClass": enemy_class,
        "turn": max(1, state.game_num_turns_in_play),
        "mulligan": mull,
        "mana": state.my_total_mana,
        "remaining": state.my_last_mana,
        "enemyHand": state.oppo_hand_card_num,
        "own": own,
        "enemy": side(state, "oppo", visible),
        "hand": [piece(c, visible.get(str(c.entity_id))) for c in hand],
        "choiceSource": str(choice.get("source") or ""),
        "gifts": {
            k: gift
            for k in offers
            if (gift := getattr(state, "choice_gifts", {}).get(k))
        },
        "offers": [{"id": k, "card": v["cardId"]} for k, v in offers.items()],
        "allowed": [dict(zip(FIELDS, m, strict=True)) for m in moves],
        "spent": spent,
    }
    started = time.perf_counter()
    out = engine.request(request)
    if observe:
        return out
    diagnostics = out.get("diagnostics", {})
    if diagnostics:
        logger = logging.getLogger(__name__)
        logger.debug(
            "local_ai total_ms=%.1f diagnostics=%s",
            1000 * (time.perf_counter() - started),
            diagnostics,
        )
        if diagnostics.get("unmatched"):
            logger.warning("本地模拟器未匹配的客户端动作 %s", diagnostics["unmatched"])
    if mull:
        keep = set(out["selected"])
        if out["kind"] != "keep" or not keep.issubset({str(c.entity_id) for c in hand}):
            raise ValueError("invalid keep list")
        return {
            "actionName": "replace",
            "card": [ref(c) for c in hand if str(c.entity_id) not in keep],
        }
    if offers:
        if out["kind"] != "choice" or len(out["selected"]) != 1:
            raise ValueError("invalid native choice")
        selected = offers[out["selected"][0]]
        assembly = ui.get("assemble") or {}
        if choice.get("display") == "Assemble" or assembly.get("shown"):
            if (
                not assembly.get("shown")
                or assembly.get("id") != choice.get("id")
                or assembly.get("source") != choice.get("source")
            ):
                raise ValueError("assemble_context_changed")
            options = [
                o
                for o in assembly.get("options", [])
                if o.get("entity_id") == selected["entityId"]
                and o.get("card_id") == selected["cardId"]
            ]
            if len(options) != 1 or options[0].get("index") not in (1, 2, 3, 4):
                raise ValueError("assemble_option_missing")
            return {
                "actionName": "assemble",
                "target": dict(selected, ZONE_POSITION=options[0]["index"]),
            }
        return {"actionName": "choose", "card": selected}
    result = moves[tuple(out[k] for k in FIELDS)]
    if result["actionName"] == "common_action":
        branches = next(
            (
                o["abilities"]
                for o in ui["options"]
                if o.get("abilities") and str(o["entity_id"]) == out["source"]
            ),
            None,
        )
        if branches:
            result = ability_plan(engine, request, result, branches)
    if (
        result["actionName"] in ("play_minion", "play_location")
        and out.get("slot", -1) >= 0
    ):
        result["position"] = out["slot"] + 1
    return result


def ability_plan(engine, request, action, branches):
    """Continue activation in the same simulator; issue one verified UI plan."""
    source = str(action["card"]["entityId"])

    def pick(stage, offers):
        prompt = dict(
            request,
            allowed=[],
            choiceSource=source,
            offers=offers,
            choiceId=f"{request['optionId']}:{source}:{stage}",
        )
        reply = engine.request(prompt)
        selected = reply.get("selected") or []
        if (
            reply.get("kind") != "choice"
            or len(selected) != 1
            or selected[0] not in {o["id"] for o in offers}
        ):
            raise ValueError("ability_choice_mismatch")
        return selected[0]

    choices = {str(b["entity_id"]): b for b in branches}
    if len(choices) != len(branches):
        raise ValueError("duplicate_ability")
    selected = pick(
        "skill", [{"id": k, "card": b["card_id"]} for k, b in choices.items()]
    )
    branch = choices[selected]
    result = dict(action, subOption={"entityId": selected, "cardId": branch["card_id"]})
    targets = [str(t) for t in branch["targets"]]
    if not targets:
        return result
    pool = {}
    for side, key in (("own", "target"), ("enemy", "opp-target")):
        group = request[side]
        for position, card in enumerate(group["board"], 1):
            pool[card["id"]] = key, card["card"], position
        hero = group["hero"]
        pool[hero["id"]] = key + "-hero", hero["card"], 0
    if not set(targets) <= pool.keys():
        raise ValueError("ability_target_changed")
    target = pick("target", [{"id": k, "card": pool[k][1]} for k in targets])
    key, _, position = pool[target]
    result[key] = {"entityId": target, "position": position}
    return result


class NativePolicy:
    rate_enabled = None
    estimate = None

    def __init__(self, root, logs):
        from src.app_paths import user_data_dir
        from src.card_compatibility import CardCoverage
        from src.native_service import NativeEngine

        self.logs = logs
        self.engine = NativeEngine(root)
        try:
            self.coverage = CardCoverage(self.engine, root, user_data_dir())
        except BaseException:
            self.engine.close()
            raise
        self.deck = None
        self.match = None
        self.pending = None
        self.enemy = None
        self.opening_failure = None

    def request(self, request):
        self.estimate = None
        from src.decision_metrics import count
        match = request.get("matchId")
        self.decision_source = "ema1301"
        if (
            self.rate_enabled
            and self.rate_enabled()
            and not (request.get("offers") or request.get("mulligan"))
        ):
            request = dict(request, includeRate=True)
        # A transient animation can invalidate the post-search read. Reuse only
        # the identical simulator input; LiveCapture must still recheck the UI.
        # Legal moves are a set. A UI refresh may enumerate them differently
        # before the attack is sent. Keep all board, target and event checks.
        cache_input = request
        if request.get("allowed") and not (request.get("offers") or request.get("mulligan")):
            cache_input = dict(
                request,
                allowed=sorted(request["allowed"], key=lambda m: tuple(m.get(k) or "" for k in FIELDS)),
            )
        key = json.dumps(cache_input, sort_keys=True, allow_nan=False)
        if self.pending and self.pending[0] == key:
            self.estimate = getattr(self, "_cached_estimate", None)
            self.decision_source = getattr(self, "_cached_source", "ema1301")
            return self.pending[1]
        self.pending = None
        failure = getattr(self, "opening_failure", None)
        if failure and key == failure[0] and time.monotonic() < failure[1]:
            raise ValueError(failure[2])
        self.opening_failure = None
        coverage = getattr(self, "coverage", None)
        missing = coverage.inspect(request) if coverage else set()
        # Cenarius resolves these tokens through the parent battlecry. They
        # aren't playable spells, so their standalone Implemented flag is false.
        tokens = {"EDR_209a", "EDR_209b"}
        cenarius = (
            missing == tokens
            and len(request.get("offers") or []) == 2
            and {x["card"] for x in request["offers"]} == tokens
            and any(
                x["card"] == "EDR_209" and x["id"] == request.get("choiceSource")
                for x in request.get("own", {}).get("board", [])
            )
        )
        if cenarius:
            missing = set()
        def fallback(cards, preferred=None):
            count(match, rule=1)
            self.decision_source = "本地规则（非模型）"
            result = (coverage.fallback(request, cards, preferred)
                      if preferred else coverage.fallback(request, cards))
            if request.get("matchId") and request.get("optionId") and not (
                request.get("offers") or request.get("mulligan") or request.get("observe")
            ):
                self.pending = (key, result)
                self._cached_estimate = None
                self._cached_source = self.decision_source
            return result

        # Distinguish a forced end from choosing to pass over a playable card.
        # Check the original packet, never the hand-filtered action list.
        allowed = request.get("allowed") or []
        if (missing and len(allowed) == 1 and allowed[0].get("kind") == "end"
                and request.get("optionId") and match
                and not any(request.get(k) for k in ("observe", "mulligan", "offers"))):
            count(match, forced_end=1)
            self.decision_source = "客户端唯一合法动作"
            result = dict(allowed[0])
            self.pending = (key, result)
            self._cached_source = self.decision_source
            self._cached_estimate = None
            return result
        # The pinned simulator has no Forge task. Preserve the full hand and
        # explicitly reserve this action for the executor if search would pass.
        forge = next((m for m in allowed if m.get("kind") == "forge"), None)
        if forge and coverage and not missing:
            count(match, external_forge=1)
            ordinary = [m for m in allowed if m.get("kind") != "forge"]
            if not any(m.get("kind") != "end" for m in ordinary):
                return fallback(set(), forge)
            request = dict(request, allowed=ordinary)
        reduced = coverage.reduced_hand(request, missing) if missing else None
        if reduced:
            count(match, reduced=1)
        if missing and not reduced:
            return fallback(missing)
        try:
            try:
                result = self.engine.request(reduced or request)
            except ValueError as error:
                # The bridge discards the failed mirror. Re-import once, without
                # repeating any client input, on invalid upstream snapshots.
                if not str(error).startswith(
                    (
                        "SerializationException: Invalid history facts snapshot",
                        "NullReferenceException:",
                    )
                ):
                    raise
                result = self.engine.request(reduced or request)
        except ValueError as exc:
            reason = str(exc).removeprefix("Exception: ")
            count(match, engine_errors=1, unmatched_errors=int(reason.startswith("unmatched_legal_actions")))
            if (coverage and request.get("allowed") and
                    reason.startswith(("unmatched_legal_actions", "no_matching_actions",
                                       "SerializationException: Invalid history facts snapshot"))):
                # Keep branch identities for the executor. A rejected but known
                # card must still use the branch evaluator, not enumeration order.
                sources = {m["source"] for m in request["allowed"]
                           if m.get("kind") == "play" and m.get("choose")}
                failed = {c["card"] for c in request.get("hand", []) if c["id"] in sources}
                return fallback(missing | failed)
            if coverage and (
                reason.startswith(("unmatched_legal_actions", "no_matching_actions"))
                or (reduced and reason.startswith("KeyNotFoundException:"))
            ):
                return fallback(missing)
            if coverage and str(exc).startswith("KeyNotFoundException:"):
                import re

                found = re.search(r"key '([A-Za-z0-9_]+)'", str(exc))
                if found and (request.get("offers") or found[1] in coverage.checked):
                    return fallback({found[1]})
            # Avoid repeatedly constructing the same invalid opening on every frame.
            if (request.get("mulligan") and "opening_size_mismatch" in str(exc)) or str(
                exc
            ).startswith("KeyNotFoundException:"):
                self.opening_failure = (key, time.monotonic() + 1.0, str(exc))
            raise
        if reduced and result.get("kind") == "attack":
            # A reduced-hand search cannot see attack buffs. Check before
            # spending the one attack that could benefit from the effect.
            from src.historical_choices import choose
            option = choose(request, missing, coverage.cards)
            if option and option.get("choose") in {
                "YOG_529a", "SW_422b", "JAM_027a", "EX1_160b", "EX1_573a"
            }:
                return fallback(missing, option)
        info = result.get("diagnostics", result)
        count(match, requests=1, gaps=int(bool(info.get("gaps"))),
              recovery=int(bool(info.get("recovery"))), unmatched=int(bool(info.get("unmatched"))),
              resolved_picks=info.get("resolvedPicks") or 0, hidden_samples=info.get("hiddenSamples") or 0,
              token_bindings=info.get("tokenBindings") or 0,
              reply_draws=result.get("replyDraws") or 0, reused=int(bool(info.get("reused"))),
              rejected=int(bool(info.get("rejected"))),
              rejected_single=int(bool(info.get("rejected")) and result.get("via") == "single"),
              rejected_search=int(bool(info.get("rejected")) and result.get("via") == "search"),
              searches=int(result.get("via") == "search"),
              search_ms=round(info.get("searchMs") or 0))
        if forge and coverage and not missing and result.get("kind") == "end":
            return fallback(set(), forge)
        if cenarius and info.get("choiceMode") == "generic":
            # No suspended battlecry after a cold import. Generic discovery
            # adds a card to hand, which is not this effect.
            return fallback(tokens)
        if (
            coverage
            and result.get("kind") == "end"
            and (reduced or info.get("unmatched"))
            and any(m["kind"] != "end" for m in request.get("allowed", []))
        ):
            return fallback(missing)
        if request.get("includeRate"):
            valid = (
                not missing and not forge
                and not info.get("gaps")
                and not info.get("unmatched")
                and not info.get("recovery")
                and (not request.get("observe") or result.get("observed"))
            )
            self.estimate = (key, info.get("winRate") if valid else None)
        if info.get("gaps"):
            logging.getLogger(__name__).debug(
                "local_ai corrected from client %s", info["gaps"]
            )
        if info.get("recovery"):
            logging.getLogger(__name__).debug(
                "本地 AI 已根据客户端状态重新同步 %s", info["recovery"]
            )
        if (
            request.get("matchId")
            and (request.get("optionId") or request.get("observe"))
            and not (request.get("mulligan") or request.get("offers"))
        ):
            self.pending = (key, result)
            self._cached_estimate = self.estimate
            self._cached_source = self.decision_source
        return result

    def observe_frame(self, state):
        self.estimate = None
        if self.match is None or not self.deck or getattr(self, "next_deck", False):
            return
        if state.is_end:
            self.engine.request(
                {
                    "finish": True,
                    "matchId": str(self.match),
                    "events": model_events(state),
                }
            )
            self.match = self.pending = None
            self.opening_failure = None
            return
        if not self.enemy or state.is_my_turn or state.game_step != "MAIN_ACTION":
            return
        native_decide(
            self, state, {"phase": "observe"}, self.deck, self.enemy, self.match
        )

    def close(self):
        self.engine.close()

    def bind_deck(self, name, deck_id=None):
        decks = read_decks(self.logs)
        deck = (
            next((d for d in decks if str(d.deck_id) == str(deck_id)), None)
            if deck_id
            else first_named_deck(decks, name)
        )
        if not deck or not deck.code or deck.mode != "standard":
            raise ValueError("本地 AI 需要 Decks.log 中所选标准套牌代码")
        code = default_hero_code(deck.code, deck.hero_class)
        if getattr(self, "coverage", None):
            self.coverage.deck(code)
        self.engine.request({"deck": code, "validate": True})
        self.deck = code
        self.next_deck = True

    def decide_frame(self, state, ui, match):
        self.estimate = None
        if self.match != match or not self.deck:
            if not getattr(self, "next_deck", False):
                import FSM_action

                self.bind_deck(FSM_action.desired_deck_name)
            self.pending = None
            self.opening_failure = None
            self.next_deck = False
            self.match = match
        enemy = hero_classes().get(state.oppo_hero.card_id, "UNKNOWN")
        if enemy == "UNKNOWN":
            raise ValueError("等待对手英雄职业")
        self.enemy = enemy
        return native_decide(self, state, ui, self.deck, enemy, match)
