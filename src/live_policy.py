"""Experimental local policy provider. No input API or connection to the box."""

import hashlib
import json
import time
from pathlib import Path

from src.box_component_data import BoxDataUnavailable, ComponentFrame, action_text
from src.local_decision import decide, project

# AutoStone action IDs are not the game's PowerKeyword values. A POWER
# carries the source, plus an optional mechanic and per-card alternatives.
NEUTRAL = {"", "TAG_NOT_SET", "POWER_KEYWORD_INVALID", "NONE", "INVALID", "0"}
HAND_PLAY = {
    "BATTLECRY",
    "COMBO",
    "OUTCAST",
    "FINALE",
    "LIFESTEAL",
    "CHOOSE_ONE",
    "CHOOSE_ONE_OPTION",
}
DECK_ACTIONS = {
    "FORGE": "FORGE",
    "TRADE": "TRADE",
    "TRADE_CARD": "TRADE",
    "TRADEABLE": "TRADE",
    "PREPARE": "PREPARE",
    "PREPARE_CARD": "PREPARE",
}


def normalize_options(state, ui, lookup=None):
    attackers = {str(c.entity_id) for c in [state.my_hero, *state.my_minions] if c}
    enemies = {str(c.entity_id) for c in [state.oppo_hero, *state.oppo_minions] if c}
    hand = {str(c.entity_id) for c in state.my_hand_cards}
    locations = {str(c.entity_id) for c in state.my_locations}
    power = str(state.my_hero_power.entity_id) if state.my_hero_power else None
    gods = {
        str(c["entity_id"])
        for c in ui.get("board", [])
        if c.get("old_god") in (1, True, "1")
    }
    actions, skipped = [], []
    for raw in ui.get("options", []):
        typ = raw.get("type")
        if typ == "END_TURN":
            if ui.get("end_turn_ready") is True and raw.get("error") in (
                "NONE",
                "INVALID",
                "",
                None,
            ):
                actions.append(
                    dict(
                        raw,
                        entity_id="0",
                        error="NONE",
                        keyword="",
                        targets=[],
                        subs=[],
                    )
                )
            continue
        if raw.get("error") != "NONE":
            continue
        key = str(raw.get("keyword") or "").upper()
        src = str(raw["entity_id"])
        neutral = key in NEUTRAL
        targets = raw.get("targets") or []
        subs = raw.get("subs") or []
        action = None
        # Power.log omits the keyword for the separate Forge action. Require
        # either a sibling Choose One packet or a cost that rules out casting.
        if (typ == "POWER" and neutral and not subs and not targets
                and getattr(state, "my_last_mana", 0) >= 2
                and any(str(c.entity_id) == src and c.card_id == "DEEP_027"
                        and (c.current_cost > state.my_last_mana or any(
                            str(other.get("entity_id")) == src and other.get("subs")
                            for other in ui["options"])) for c in state.my_hand_cards)):
            key = "FORGE"
        if (
            raw.get("prepare_hint") == "JAIL_906"
            and neutral
            and typ == "POWER"
            and any(
                str(c.entity_id) == src
                and c.card_id == "JAIL_906"
                and c.current_cost > state.my_last_mana >= 1
                for c in state.my_hand_cards
            )
        ):
            key = "PREPARE"
        if src in hand and (
            typ in DECK_ACTIONS or (typ == "POWER" and key in DECK_ACTIONS)
        ):
            if not subs and all(str(t) == src for t in targets):
                action = DECK_ACTIONS.get(typ) or DECK_ACTIONS[key]
                targets = []
        elif (
            src in hand
            and typ in ("POWER", "PLAY_CARD")
            and (neutral or key in HAND_PLAY)
            or src in locations
            and typ in ("POWER", "ACTIVATE_LOCATION")
            and (neutral or key in ("LOCATION", "ACTIVATE_LOCATION"))
            or src == power
            and typ in ("POWER", "HERO_POWER")
            and (neutral or key == "HERO_POWER")
        ):
            action = "POWER"
        elif src in attackers and typ in (
            "ATTACK",
            "POWER",
            "HERO_ATTACK",
            "MINION_ATTACK",
            "ACTIVATE_OLD_GOD",
        ):
            if (
                targets
                and all(str(t) in enemies for t in targets)
                and (neutral or key == "ATTACK")
            ):
                action = "ATTACK"
            elif not targets and (
                key == "OLD_GOD"
                or (key == "ACTIVATABLE_MINION" and src in gods)
                or typ == "ACTIVATE_OLD_GOD"
                or (neutral and src in gods)
            ):
                action = "OLD_GOD"
        if action is None or (subs and action not in ("POWER", "OLD_GOD")):
            skipped.append((typ, key))
            continue
        o = dict(raw, type=action, keyword="", targets=targets, subs=[])
        if not subs:
            actions.append(o)
            continue
        if action == "OLD_GOD":
            abilities = []
            for sub in subs:
                if sub.get("error") != "NONE":
                    continue
                entity = str(sub["entity_id"])
                cid = sub.get("card_id") or (lookup(entity) if lookup else None)
                if not cid or "targets" not in sub:
                    raise BoxDataUnavailable("component_option_mismatch")
                abilities.append(dict(sub, card_id=cid))
            if abilities:
                actions.append(dict(o, abilities=abilities))
            continue
        # Never borrow a target from a sibling branch. The public snapshot
        # may have no branch-specific targets; do not invent them.
        for n, sub in enumerate(subs, 1):
            if sub.get("error") != "NONE":
                continue
            entity = str(sub["entity_id"])
            cid = sub.get("card_id") or (lookup(entity) if lookup else None)
            if not cid or (targets and "targets" not in sub):
                skipped.append(("suboption", key))
                continue
            actions.append(
                dict(
                    o,
                    targets=sub.get("targets", []),
                    branch=n,
                    sub_card={"cardId": cid, "entityId": entity},
                )
            )
    if skipped and not any(o["type"] != "END_TURN" for o in actions):
        raise ValueError("unmapped legal option: " + str(sorted(set(skipped), key=str)))
    return dict(ui, options=actions, unmapped_options=sorted(set(skipped), key=str))


def choice_action(state, ui, policy):
    choice = ui["choice"]
    cards = [c for c in choice["cards"] if c.get("active") is not False]
    if (
        not cards
        or choice.get("count_max") not in (None, 1)
        or any(not c.get("card_id") or c.get("choice_ready") is False for c in cards)
    ):
        raise ValueError("choice not ready or multi-select")
    base = dict(
        ui,
        choice={},
        selected_source=None,
        target_mode=False,
        option_id=choice.get("id") or 0,
        options=[
            {"type": "END_TURN", "entity_id": "0", "error": "NONE", "targets": []}
        ],
    )
    sample, _ = project(state, base)
    tokens = sample["State"]["Tokens"]
    sample["State"]["Dense128"][105] = 1
    template = sample["Actions"].pop()
    for i, c in enumerate(cards):
        tokens.append(
            {"Zone": 8, "Slot": min(i, 7), "CardId": c["card_id"], "Attrs": [0.0] * 56}
        )
        sample["Actions"].append(
            dict(
                template,
                ActionType=4,
                TargetTokenIdx=len(tokens),
                HasTarget=True,
                TargetCardId=c["card_id"],
            )
        )
    c = cards[policy.choose(sample)]
    return {
        "actionName": "choose",
        "card": {"cardId": c["card_id"], "entityId": c["entity_id"]},
    }


def assembly_view(ui):
    choice = ui.get("choice") or {}
    panel = ui.get("assemble") or {}
    if not panel.get("shown") and not (
        choice.get("shown") and choice.get("display") == "Assemble"
    ):
        return None
    cards = choice.get("cards") or []
    buttons = panel.get("options") or []
    expected = choice.get("entity_ids") or []
    ids = {c.get("entity_id") for c in cards}
    if (
        not choice.get("shown")
        or not panel.get("shown")
        or panel.get("submitted")
        or panel.get("closing")
        or choice.get("id") is None
        or choice.get("source") is None
        or panel.get("id") != choice.get("id")
        or panel.get("source") != choice.get("source")
        or not (panel.get("target") or {}).get("entity_id")
        or not cards
        or len(cards) != len(buttons)
        or len(ids) != len(cards)
        or not all(ids)
        or (expected and ids != set(expected))
        or any(
            not c.get("card_id")
            or c.get("choice_ready") is not True
            or c.get("active") is False
            for c in cards
        )
        or {b.get("index") for b in buttons} != set(range(1, len(buttons) + 1))
        or any(
            b.get("active") is not True or (b.get("point") or {}).get("z", 0) <= 0
            for b in buttons
        )
        or {(c.get("entity_id"), c.get("card_id")) for c in cards}
        != {(b.get("entity_id"), b.get("card_id")) for b in buttons}
    ):
        raise BoxDataUnavailable("component_option_mismatch")
    return (panel.get("target") or {}).get("entity_id"), tuple(
        (b.get("entity_id"), b.get("index")) for b in buttons
    )


def decision_view(ui):
    """Only decision data, excluding hit points and transient animation coordinates."""
    fields = (
        "entity_id",
        "card_id",
        "position",
        "cost",
        "attack",
        "health",
        "damage",
        "exhausted",
        "divine_shield",
        "prepared",
        "preparing",
        "abilities_used",
    )
    choice = ui.get("choice") or {}
    return (
        assembly_view(ui),
        tuple(
            tuple(tuple(c.get(k) for k in fields) for c in (ui.get(zone) or []) if c)
            for zone in ("hand", "board", "enemy_board")
        ),
        tuple(
            tuple((ui.get(zone) or {}).get(k) for k in fields)
            for zone in ("hero", "power", "enemy_hero")
        ),
        choice.get("source"),
        tuple(
            (c.get("active"), c.get("choice_ready")) for c in choice.get("cards", [])
        ),
    )


def stale_entities(state, ui):
    """An entity can transform without changing its ID or board position."""
    cards = {
        str(c.entity_id): c.card_id
        for c in (
            *state.my_hand_cards,
            *state.my_minions,
            *state.oppo_minions,
            *state.my_locations,
            *state.oppo_locations,
            state.my_hero_power,
        )
        if c
    }
    for group in ("hand", "board", "enemy_board", "power"):
        entries = [ui.get(group)] if group == "power" else ui.get(group) or []
        for item in entries:
            if item and item.get("card_id"):
                eid = str(item.get("entity_id"))
                if eid in cards and cards[eid] != item["card_id"]:
                    return True
    if (ui.get("choice") or {}).get("shown"):
        return False
    # A battlecry may still be listed as a hand play between the minion
    # entering play and its discovery being shown. Never replay that card.
    board = {str(c.entity_id) for c in state.my_minions}
    return any(
        opt.get("type") in ("POWER", "PLAY_CARD")
        and opt.get("error") == "NONE"
        and opt.get("keyword") == "BATTLECRY"
        and str(opt.get("entity_id")) in board
        for opt in ui.get("options", [])
    )


class LiveCapture:
    uses_planned_choices = True

    def __init__(self, policy, reader, state_supplier, window_reader, matches, runtime):
        self.policy = policy
        self.rate_consumer = None
        self.reader = reader
        self.state_supplier = state_supplier
        self.window_reader = window_reader
        self.matches = matches
        self.path = Path(runtime) / "local-policy.json"
        self.last = None
        self.last_log = None
        self.match = None
        self.lookup = None
        self.single_game = True
        self.expected_type = "GT_CASUAL"
        self.notice = None
        self.skipped_notice = None
        self.timeline = None
        self.rewind_until = 0.0
        self.pending_prompt = None

    def check_choice_transition(self, state, ui, match):
        # Rewind can publish a playable-looking option before the next discovery.
        timeline = (match.match_id, getattr(state, "timeline_generation", 0))
        now = time.monotonic()
        if self.timeline != timeline:
            rewound = self.timeline is not None and self.timeline[0] == match.match_id
            self.timeline = timeline
            self.rewind_until = now + 0.15 if rewound else 0.0
            self.pending_prompt = None
        if (ui.get("choice") or {}).get("shown"):
            self.rewind_until = 0.0
            self.pending_prompt = None
            return
        if getattr(state, "discover_choice_count", None):
            key = (match.turn, state.general_choice_id)
            if self.pending_prompt is None or self.pending_prompt[0] != key:
                self.pending_prompt = (key, now)
            # A missed resolution in a truncated log must not block a turn.
            if now - self.pending_prompt[1] < 10:
                raise BoxDataUnavailable("component_option_mismatch")
        else:
            self.pending_prompt = None
        if now < self.rewind_until or ui.get("response_mode") == "CHOICE":
            raise BoxDataUnavailable("component_option_mismatch")

    def observe_frame(self, state):
        if not self.match or not hasattr(type(self.policy), "observe_frame"):
            return
        if getattr(state, "game_generation", None) != getattr(self, "generation", None):
            return
        try:
            self.policy.observe_frame(state)
            if (
                self.rate_consumer
                and not state.is_end
                and state.game_step == "MAIN_ACTION"
            ):
                self.rate_consumer(state, self.policy.estimate)
            self.last = None
        except (ValueError, KeyError, AttributeError, TypeError) as error:
            if self.notice != ("observe", str(error)):
                print("本地 AI 暂未同步客户端变化", error, flush=True)
                self.notice = ("observe", str(error))

    @staticmethod
    def crop_recommendation(frame):
        return frame

    def capture(self):
        return self._capture_frame(None)

    def _capture_frame(self, retry_scope):
        match = self.matches.snapshot()
        trigger = (
            match.phase == "waiting"
            and getattr(self.matches, "step", None) == "MAIN_START_TRIGGERS"
        )
        if not trigger and match.phase not in ("mulligan", "player_turn"):
            raise BoxDataUnavailable("waiting_component_packet")
        if not self.single_game and match.match_id != self.match:
            self.last = self.notice = self.match = None
            self.skipped_notice = None
        if self.match is None:
            self.match = match.match_id
        if not self.match or self.match != match.match_id:
            raise SystemExit("experiment match changed")
        state = self.state_supplier()
        self.generation = getattr(state, "game_generation", None)
        scope = (
            self.match,
            self.generation,
            getattr(state, "timeline_generation", 0),
            match.turn,
        )
        if retry_scope is not None and retry_scope != scope:
            raise BoxDataUnavailable("component_option_mismatch")
        ui = self.reader.snapshot(0 if retry_scope is not None else 0.05)
        if ui and ui.get("game_type") and ui["game_type"] != self.expected_type:
            raise SystemExit("Unexpected game type: " + str(ui["game_type"]))
        if not ui or ui.get("game_busy") or state.is_end:
            raise BoxDataUnavailable("waiting_component_packet")
        from src.special_action_flow import (
            normalize_rewind_choice,
            normalize_target_choice,
        )

        ui = normalize_target_choice(normalize_rewind_choice(ui))
        mull = match.phase == "mulligan"
        choice = ui.get("choice") or {}
        if ui.get("pending_choice_target") and (
            choice.get("display") != "Target"
            or not choice.get("shown")
            or choice.get("id") in ui.get("answered_choice_ids", [])
            or any(c.get("choice_ready") is not True for c in choice.get("cards", []))
        ):
            raise BoxDataUnavailable("component_option_mismatch")
        if hasattr(type(self.policy), "decide_frame") and stale_entities(state, ui):
            self.last = None
            if retry_scope is None:
                return self._capture_frame(scope)
            raise BoxDataUnavailable("component_option_mismatch")
        if not mull:
            self.check_choice_transition(state, ui, match)
        if trigger and (
            not choice.get("shown")
            or not choice.get("cards")
            or choice.get("id") is None
            or state.game_step != "MAIN_START_TRIGGERS"
            or any(c.get("choice_ready") is not True for c in choice["cards"])
        ):
            raise BoxDataUnavailable("waiting_component_packet")
        if mull:
            ui = dict(ui, phase="mulligan")
        elif ui.get("is_my_turn") is not True or not state.is_my_turn:
            raise BoxDataUnavailable("waiting_component_packet")
        elif not choice.get("shown") and (
            ui.get("option_id") is None
            or match.option_id != ui["option_id"]
            or ui.get("input_enabled") is not True
        ):
            raise BoxDataUnavailable("component_option_mismatch")
        hand = [str(c.entity_id) for c in state.my_hand_cards]
        if ui.get("hand") and hand != [str(c["entity_id"]) for c in ui["hand"]]:
            raise BoxDataUnavailable("local_hand_sync")
        offered_ids = [
            (c.get("entity_id"), c.get("card_id")) for c in choice.get("cards", [])
        ]
        branches = getattr(self.matches, "branches", None)
        from src.local_branches import BranchTargets

        enrich = (
            isinstance(branches, BranchTargets) and not mull and not choice.get("shown")
        )
        if enrich:
            ui = branches.enrich(ui)
        view = decision_view(ui)
        key = (
            view,
            getattr(state, "timeline_generation", 0),
            self.match,
            match.phase,
            match.turn,
            ui.get("option_id"),
            hand,
            choice.get("id"),
            choice.get("shown"),
            choice.get("instance"),
            offered_ids,
            ui.get("end_turn_ready"),
            ui.get("options") if not mull else None,
        )
        digest = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
        if not self.last or self.last[0] != digest:
            started = time.monotonic()
            try:
                if hasattr(type(self.policy), "decide_frame"):
                    if not mull and not choice.get("shown"):
                        ui = normalize_options(state, ui, self.lookup)
                        if ui["unmapped_options"] and self.skipped_notice != (
                            digest,
                            "skipped",
                        ):
                            self.skipped_notice = (digest, "skipped")
                            print(
                                "本地 AI 已排除未映射的动作",
                                ui["unmapped_options"],
                                flush=True,
                            )
                    result = self.policy.decide_frame(state, ui, match.match_id)
                    fresh = self.reader.snapshot(0)
                    latest = self.matches.snapshot()
                    if (
                        not fresh
                        or fresh.get("game_busy")
                        or latest.match_id != match.match_id
                        or latest.phase != match.phase
                        or (trigger and self.matches.step != "MAIN_START_TRIGGERS")
                        or latest.turn != match.turn
                        or (not mull and fresh.get("is_my_turn") is not True)
                    ):
                        raise BoxDataUnavailable("component_option_mismatch")
                    fresh = normalize_target_choice(normalize_rewind_choice(fresh))
                    if enrich:
                        fresh = branches.enrich(fresh)
                    current = fresh.get("choice") or {}
                    if (
                        bool(fresh.get("pending_choice_target"))
                        != bool(ui.get("pending_choice_target"))
                        or (
                            ui.get("pending_choice_target")
                            and current.get("id")
                            in fresh.get("answered_choice_ids", [])
                        )
                        or decision_view(fresh) != view
                        or fresh.get("option_id") != ui.get("option_id")
                        or (
                            not mull
                            and not choice.get("shown")
                            and (
                                fresh.get("options") != key[-1]
                                or fresh.get("input_enabled") is not True
                                or fresh.get("end_turn_ready")
                                != ui.get("end_turn_ready")
                            )
                        )
                        or any(
                            current.get(k) != choice.get(k)
                            for k in ("shown", "id", "instance")
                        )
                        or [
                            (c.get("entity_id"), c.get("card_id"))
                            for c in current.get("cards", [])
                        ]
                        != offered_ids
                        or (
                            fresh.get("hand")
                            and [str(c["entity_id"]) for c in fresh["hand"]] != hand
                        )
                    ):
                        raise BoxDataUnavailable("component_option_mismatch")
                    if (
                        self.rate_consumer
                        and not mull
                        and not choice.get("shown")
                        and self.rate_consumer(
                            state,
                            None
                            if ui.get("unmapped_options")
                            else self.policy.estimate,
                        )
                    ):
                        raise BoxDataUnavailable("component_option_mismatch")
                elif choice.get("shown") and not mull:
                    result = choice_action(state, ui, self.policy)
                else:
                    if not mull:
                        ui = normalize_options(state, ui, self.lookup)
                        if ui["unmapped_options"] and self.skipped_notice != (
                            digest,
                            "skipped",
                        ):
                            self.skipped_notice = (digest, "skipped")
                            print(
                                "本地 AI 已排除未映射的动作",
                                ui["unmapped_options"],
                                flush=True,
                            )
                    result = decide(
                        "hearthmagician", state=state, ui=ui, policy=self.policy
                    ).component_action
            except (ValueError, KeyError, AttributeError, TypeError) as exc:
                if self.notice != (digest, str(exc)):
                    self.notice = (digest, str(exc))
                    print(
                        "模型暂不可执行",
                        match.phase,
                        str(exc),
                        "option",
                        ui.get("option_id"),
                        flush=True,
                    )
                from src.decision_metrics import count
                count(match.match_id, local_model_error=1)
                raise BoxDataUnavailable("local_model_error") from exc
            self.last = (digest, result)
            source = getattr(self.policy, "decision_source", "ema1301")
            if not isinstance(source, str):
                source = "ema1301"
            signature = (match.match_id, match.phase, match.turn, ui.get("option_id"),
                         choice.get("id"), source, json.dumps(result, sort_keys=True))
            if signature != self.last_log:
                self.last_log = signature
                print(source, match.phase, match.turn, ui.get("option_id"), result,
                      round(1000 * (time.monotonic() - started)), "ms", flush=True)
        payload = {
            "status": 2,
            "data": [self.last[1]],
            "optionId": ui.get("option_id"),
            "choiceId": choice.get("id") if choice.get("id") is not None else -1,
        }
        return ComponentFrame(
            digest,
            time.time(),
            self.window_reader(),
            digest,
            digest,
            action_text(payload),
            payload,
        )
