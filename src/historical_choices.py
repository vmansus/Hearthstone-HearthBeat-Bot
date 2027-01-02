"""Short-horizon effect simulation for historical Choose One cards outside the model.

Only the first move of a line is returned. All choices, costs and targets come
from the current client packet. No future branch is submitted speculatively.
"""

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Unit:
    attack: int
    health: int
    treant: bool = False
    ready: bool = False
    taunt: bool = False


@dataclass(frozen=True)
class Position:
    mana: int
    hero_attack: int
    armor: int
    units: tuple
    spaces: int

    def summon(self, count):
        n = min(self.spaces, count)
        return replace(
            self, spaces=self.spaces - n, units=self.units + (Unit(2, 2, True),) * n
        )

    def play(self, branch, cost):
        if not 0 <= cost <= self.mana:
            return None
        p = replace(self, mana=self.mana - cost)
        if branch == "YOG_529a":
            return replace(p, hero_attack=p.hero_attack + p.mana, mana=0)
        if branch == "YOG_529b":
            return replace(p, armor=p.armor + 2 * p.mana, mana=0)
        if branch == "SW_422a":
            return p.summon(1)
        if branch == "SW_422b":
            return replace(
                p, units=tuple(replace(u, attack=u.attack + 1) for u in p.units)
            )
        if branch in ("TTN_926a", "TTN_926b"):
            # The 5/5 body occupies a slot before the summoned Treants.
            if not p.spaces:
                return None
            p = replace(p, spaces=p.spaces - 1, units=p.units + (Unit(5, 5),))
        if branch == "TTN_926a":
            return p.summon(3)
        if branch == "TTN_926b":
            return replace(
                p,
                units=tuple(Unit(5, 5, taunt=True) if u.treant else u for u in p.units),
            )
        return None

    def board_value(self):
        return sum(
            u.health + u.attack + (u.attack if u.ready else 0) + 2 * u.taunt
            for u in self.units
        )


# Relative utility for effects which cannot be fully resolved without a new
# server response (draw, discover, random generation, delayed effects, etc.).
# Each pair explicitly names the card's real suffixes, not button positions.
PAIRS = {
    "AT_037": ("a", "b"),
    "AV_295": ("a", "b"),
    "DED_001": ("a", "b"),
    "DEEP_027": ("a", "b"),
    "DMF_061": ("a", "b"),
    "DRG_311": ("a", "b"),
    "ETC_375": ("a", "b"),
    "ETC_387": ("b", "c"),
    "EX1_154": ("a", "b"),
    "EX1_160": ("a", "b"),
    "GDB_851": ("a", "b"),
    "JAM_026": ("a", "b"),
    "JAM_027": ("a", "b"),
    "MAW_025": ("a", "b"),
    "ONY_018": ("t", "t2"),
    "REV_311": ("t", "t2"),
    "RLK_654": ("a", "b"),
    "SCH_607": ("a", "b"),
    "SCH_612": ("a", "b"),
    "SW_422": ("a", "b"),
    "TOY_801": ("a", "b"),
    "TSC_650": ("a", "d"),
    "TTN_926": ("a", "b"),
    "TTN_940": ("a", "b"),
    "TTN_955": ("A", "B"),
    "ULD_135": ("a", "b"),
    "WON_014": ("s", "s2"),
    "WW_821": ("t1", "t2"),
    "YOD_001": ("b", "c"),
    "YOG_529": ("a", "b"),
    "EX1_164": ("a", "b"),
    "EX1_165": ("a", "b"),
    "EX1_178": ("a", "b"),
    "EX1_573": ("a", "b"),
    "ICC_047": ("a", "b"),
    "ICC_051": ("a", "b"),
    "ICC_832": ("a", "b"),
    "NEW1_008": ("a", "b"),
    "OG_202": ("a", "b"),
}
ALIASES = {"WON_302": "OG_202", "TOY_801t": "TOY_801", "YOD_001ts": "YOD_001"}


def parent(card):
    card = card.removeprefix("CORE_")
    return ALIASES.get(card, card)


def hp(c):
    return c.get("maxHp", 0) - c.get("damage", 0) + c.get("armor", 0)


def choose(request, missing, cards):
    hand = {c["id"]: c for c in request.get("hand", [])}
    allowed = request.get("allowed", [])
    moves = []
    for m in allowed:
        c = hand.get(m.get("source"))
        if not c or m["kind"] != "play" or c["card"] not in missing:
            continue
        base = parent(c["card"])
        branch = (m.get("choose") or "").removeprefix("CORE_")
        raw = c["card"].removeprefix("CORE_")
        if raw != base and branch.startswith(raw):
            branch = base + branch[len(raw) :]
        if base in PAIRS and branch in {base + x for x in PAIRS[base]}:
            moves.append((m, branch, max(0, c.get("cost", 0))))
    if not moves:
        return None
    own = request.get("own", {})
    enemy = request.get("enemy", {})
    hero = own.get("hero") or {}
    foe = enemy.get("hero") or {}
    friends = {c["id"]: c for c in own.get("board", [])}
    foes = {c["id"]: c for c in enemy.get("board", [])}
    attacks = [m for m in allowed if m["kind"] == "attack"]
    ready = {m["source"] for m in attacks}
    hits = {m["target"] for m in attacks if m["source"] == hero.get("id")}
    mana = request.get("remaining", 0)
    units = tuple(
        Unit(
            c.get("attack", 0),
            hp(c),
            cards.get(c["card"], {}).get("name")
            in ("树人", "树人图腾", "Treant", "Treant Totem")
            or c["card"]
            in ("SW_422t", "DMF_061t2", "DRG_311t", "ETC_373t", "SCH_612t"),
            c["id"] in ready,
            bool(c.get("taunt")),
        )
        for c in friends.values()
        if cards.get(c["card"], {}).get("type") != "LOCATION"
        and not c.get("tags", {}).get("DORMANT")
    )
    p = Position(
        mana,
        hero.get("attack", 0),
        hero.get("armor", 0),
        units,
        max(0, 7 - len(friends)),
    )
    # Never interrupt an immediately available lethal attack.
    for a in attacks:
        unit = friends.get(a["source"], hero)
        if (
            a["target"] == foe.get("id")
            and 0 < hp(foe) <= unit.get("attack", 0)
            and not foe.get("shield")
        ):
            return a

    def score(move, branch, cost):
        if cost > mana:
            return -1
        t = move.get("target")
        friend = friends.get(t)
        victim = foes.get(t)
        target = victim or (foe if t and t == foe.get("id") else None)
        if branch == "YOG_529a":
            if not hits or mana <= cost or hero.get("frozen"):
                return -1
            damage = p.play(branch, cost).hero_attack
            if foe.get("id") in hits and not foe.get("shield"):
                return 1000 if 0 < hp(foe) <= damage else damage * 2
            # Do not spend the whole turn on overkill or a shield.
            return max(
                (
                    30 + v.get("attack", 0)
                    for k, v in foes.items()
                    if k in hits
                    and not v.get("shield")
                    and p.hero_attack < hp(v) <= damage
                    and hp(hero) > v.get("attack", 0)
                ),
                default=-1,
            )
        after = p.play(branch, cost)
        if after:
            if branch == "SW_422b":
                for a in attacks:
                    attacker = friends.get(a["source"])
                    if not attacker:
                        continue
                    defender = foes.get(a["target"])
                    if (
                        a["target"] == foe.get("id")
                        and not foe.get("shield")
                        and hp(foe) == attacker.get("attack", 0) + 1
                    ):
                        return 1000
                    if (
                        defender
                        and not defender.get("shield")
                        and hp(defender) == attacker.get("attack", 0) + 1
                    ):
                        return 22
            if branch == "YOG_529b":
                return (
                    (after.armor - p.armor) * (1.2 if hp(hero) <= 12 else 0.75)
                    if mana > cost
                    else -1
                )
            value = after.board_value() - p.board_value()
            if value <= 0:
                return -1
            # Look ahead one distinct card to value summon -> transform and
            # summon -> group buff. Re-evaluate on the next server packet.
            gain = max(
                (
                    q.board_value() - after.board_value()
                    for m, b, k in moves
                    if m["source"] != move["source"]
                    and (q := after.play(b, k)) is not None
                ),
                default=0,
            )
            return value + max(0, gain) * 0.95
        space = p.spaces
        n = len(units)
        draw = 4 if len(hand) < 10 else 1
        hurt = hero.get("damage", 0)
        if branch == "AT_037a":
            if not target:
                return -1
            if t == foe.get("id") and 0 < hp(foe) <= 2:
                return 1000
            return 12 if victim and hp(victim) <= 2 and not victim.get("shield") else 2
        if branch == "AT_037b":
            return 3 * min(2, space)
        if branch in ("EX1_154a", "EX1_154b", "ONY_018t2"):
            if not target:
                return -1
            dmg = {"EX1_154a": 3, "EX1_154b": 1, "ONY_018t2": 4}[branch]
            return (12 if hp(target) <= dmg and not target.get("shield") else dmg) + (
                draw if dmg == 1 else 0
            )
        if branch in ("JAM_027a", "JAM_027b", "DRG_311b"):
            if not friend:
                return -1
            return (
                7
                if branch == "JAM_027a" and (t in ready or foes)
                else 5
                if branch != "JAM_027a"
                else 2
            )
        if branch == "MAW_025a":
            return 6 if victim else -1
        if branch == "MAW_025b":
            return 7 if friend and t in ready else -1
        if branch == "GDB_851b":
            return victim.get("attack", 0) + 1 if victim else -1
        if branch == "SCH_607a":
            return hp(friend) + friend.get("attack", 0) if friend else -1
        if branch in ("NEW1_008b", "ULD_135b"):
            if not friend and t != hero.get("id"):
                return -1
            return min(
                12 if branch == "ULD_135b" else 7, (friend or hero).get("damage", 0)
            )
        if branch == "TTN_955B":
            return sum(
                3
                for c in hand.values()
                if c.get("cost", 0) > 0
                and c["id"] != move["source"]
                and cards.get(c["card"], {}).get("type") == "SPELL"
            )
        high = request.get("mana", mana) >= 9
        scores = {
            "AV_295": (draw + int(mana - cost < 5), draw + int(mana - cost >= 5)),
            "DED_001": (6 if foes else 3, 5),
            "DEEP_027": (5 if len(hand) == 1 else 1, 3),
            "DMF_061": (draw, 5 if space > 1 else -1),
            "DRG_311": (4 if space else -1, 0),
            "ETC_375": (draw, 5),
            "ETC_387": (6, 4),
            "EX1_160": (5 if space else -1, 2 * n + len(ready)),
            "GDB_851": (3 * min(2, len(foes)), 0),
            "JAM_026": (
                6
                if (own.get("power") or {}).get("exhausted") and mana - cost > 1
                else -1,
                4,
            ),
            "ONY_018": (min(hurt, 8), 0),
            "REV_311": (7 if space else -1, 4),
            "RLK_654": (12 if hp(hero) <= 12 else 5, 5 * min(2, space)),
            "SCH_607": (0, 3),
            "SCH_612": (3 * min(4, space), 4 * min(4, space) if foes else 1),
            "TOY_801": (draw, 2),
            "TSC_650": (10 if space else -1, (3 if foes else 1) * min(6, space)),
            "TTN_940": (
                6 * min(n, max(0, space - 1)),
                3 * min(len(hand) - 1, 11 - len(hand)),
            ),
            "TTN_955": (5, 0),
            "ULD_135": (9 if space else -1, 0),
            "WON_014": (1 if high else 5, draw),
            "WW_821": (4 if high else 5, 5 if high else 4),
            "YOD_001": (draw, 5 if space else -1),
            "EX1_164": (1 if high else 9, 2 * draw),
            "EX1_165": (7 if foes else 3, 5),
            "EX1_178": (6, 4),
            "EX1_573": (4 * n, 5 * min(2, max(0, space - 1))),
            "ICC_047": (n * 2, len(foes) * 2),
            "ICC_051": (6 if foes else 2, 4),
            "ICC_832": (6, 7 if foes else 4),
            "NEW1_008": (draw + 1, 0),
            "OG_202": (4 if space > 1 else -1, 1 if high else 5),
        }
        base = parent(hand[move["source"]]["card"])
        return scores[base][PAIRS[base].index(branch[len(base) :])]

    ranked = [(score(m, b, k), -k, b, m) for m, b, k in moves]
    value, _, _, best = max(ranked, key=lambda x: (*x[:3], x[3].get("target", "")))
    if value > 0:
        return best
    # An unusable branch must not be selected again by the generic fallback.
    other = [m for m in allowed if not any(m == v[0] for v in moves)]
    return next((m for m in other if m["kind"] != "end"), next(iter(other), None))
