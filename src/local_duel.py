"""The simulator is the only client. HearthBeat plays the external seat."""

import json
import socketserver
from collections import Counter
from threading import Thread
from types import SimpleNamespace

from src.local_decision import Policy, decide, project


def view(c, pos=0):
    if not c:
        return None
    return SimpleNamespace(
        entity_id=c["entity"],
        card_id=c["id"],
        cardtype=c["type"],
        current_cost=c["cost"],
        attack=c["atk"],
        health=(c["health"] or 0) + c["armor"],
        armor=c["armor"],
        max_health=c["maxHealth"] or 0,
        frozen=c["frozen"],
        immune=False,
        taunt=c["taunt"],
        divine_shield=c["shield"],
        zone_pos=pos,
    )


def snapshot(raw):
    me, other = sorted(raw["players"], key=lambda p: p["entity"] != raw["current"])
    state = SimpleNamespace(
        is_my_turn=True,
        is_end=False,
        my_total_mana=me["maxMana"],
        my_last_mana=me["mana"],
        oppo_hand_card_num=other["handCount"],
        game_num_turns_in_play=raw["turn"],
        my_hero=view(me["hero"]),
        oppo_hero=view(other["hero"]),
        my_hero_power=view(me["power"]),
        my_hand_cards=[view(c, i) for i, c in enumerate(me["hand"], 1)],
    )
    for prefix, p in (("my", me), ("oppo", other)):
        board = [view(c, i) for i, c in enumerate(p["field"], 1) if c]
        setattr(
            state, prefix + "_minions", [c for c in board if c.cardtype != "LOCATION"]
        )
        setattr(
            state, prefix + "_locations", [c for c in board if c.cardtype == "LOCATION"]
        )
    ui = {
        "option_id": raw["turn"],
        "known_deck": [{"Id": k, "Count": n} for k, n in Counter(raw["deck"]).items()],
    }
    return state, ui


def pick(raw, policy):
    legal = raw["actions"]
    if len(legal) == 1:
        return 0
    state, ui = snapshot(raw)
    if legal[0]["kind"] == "mulligan":
        ui["phase"] = "mulligan"
        result = decide("hearthmagician", state=state, ui=ui, policy=policy)
        ids = {c["entityId"] for c in result.component_action["card"]}
        return next(i for i, a in enumerate(legal) if set(a["replace"]) == ids)
    # Feed the shared projection one task per legal candidate, preserving simulator order.
    ui["options"] = []
    for a in legal:
        kind = a["kind"]
        typ = {"attack": "ATTACK", "end": "END_TURN", "choice": "END_TURN"}.get(
            kind, "POWER"
        )
        ui["options"].append(
            {
                "error": "NONE",
                "entity_id": a["source"],
                "type": typ,
                "targets": [] if a["target"] is None else [a["target"]],
            }
        )
    sample, _ = project(state, ui)
    if raw.get("choice"):
        tokens = sample["State"]["Tokens"]
        sample["State"]["Dense128"][105] = 1
        offers = {}
        for i, c in enumerate(raw["choice"]["cards"]):
            tokens.append(
                {
                    "Zone": 8,
                    "Slot": min(i, 7),
                    "CardId": c["id"],
                    "Attrs": [
                        c["cost"] / 10,
                        0,
                        c["atk"] / 10,
                        (c["health"] or 0) / 10,
                    ],
                }
            )
            offers[c["entity"]] = (len(tokens), c["id"])
    for a, task in zip(sample["Actions"], legal, strict=True):
        kind = task["kind"]
        if kind == "choice":
            idx, cid = offers[task["option"]]
            a.update(ActionType=4, TargetTokenIdx=idx, TargetCardId=cid, HasTarget=True)
        elif kind == "activate":
            if a["ActionType"] != 8:
                a["ActionType"] = 6
        elif kind in ("prepare", "trade"):
            a["ActionType"] = {"prepare": 9, "trade": 7}[kind]
        elif kind == "play" and task["index"] is not None:
            a["Position"] = task["index"]
    return policy.choose(sample)


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(90)
        for line in iter(lambda: self.rfile.readline(2_000_000), b""):
            try:
                raw = json.loads(line)
                idx = pick(raw, self.server.policy)
                self.server.counts[raw["actions"][idx]["kind"]] += 1
                self.wfile.write(f"{idx}\n".encode())
            except (
                KeyError,
                TypeError,
                ValueError,
                RuntimeError,
                IndexError,
                StopIteration,
                AttributeError,
            ) as e:
                print("external seat failed", repr(e), flush=True)
                self.wfile.write(b"error\n")
                return


def serve():
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
    server.policy = Policy()
    server.counts = Counter()
    Thread(target=server.serve_forever, daemon=True).start()
    return server
