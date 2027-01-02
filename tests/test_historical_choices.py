import unittest
from unittest.mock import Mock

from src.historical_choices import PAIRS, Unit, Position, choose, parent
from src.native_decision import NativePolicy
from src.card_compatibility import CardCoverage

# Pinned CPU simulator coverage gaps from the collectible CHOOSE_ONE catalog.
# Includes rotated CORE_ reprints, not a claim about the live generator pool.
GAPS = """AV_295 CORE_EX1_164 CORE_EX1_165 CORE_EX1_178 CORE_EX1_573
CORE_ICC_047 CORE_ICC_051 CORE_ICC_832 CORE_MAW_025 CORE_NEW1_008 CORE_REV_311
DED_001 DEEP_027 DMF_061 DRG_311 ETC_375 ETC_387 EX1_154 EX1_160 GDB_851
JAM_026 JAM_027 MAW_025 ONY_018 REV_311 RLK_654 SCH_607 SCH_612 SW_422
TOY_801 TSC_650 TTN_926 TTN_940 TTN_955 ULD_135 WON_014 WON_302 WW_821
YOD_001 YOG_529""".split()


def move(kind, source="", target="", branch=""):
    return dict(kind=kind, source=source, target=target, choose=branch)


END = move("end")
HIT = move("attack", "hero", "guard")


def snapshot():
    return dict(
        matchId="match",
        turn=17,
        optionId="80",
        remaining=6,
        mana=10,
        own=dict(
            hero=dict(id="hero", attack=1, maxHp=30, damage=5),
            board=[dict(id="ally", card="EDR_494", attack=13, maxHp=13)],
        ),
        enemy=dict(
            hero=dict(id="enemy", maxHp=6),
            board=[dict(id="guard", card="BE_013t5", attack=4, maxHp=4, taunt=1)],
        ),
        allowed=[END, HIT],
        hand=[],
    )


def add(r, card, cost=0):
    source = str(len(r["hand"]) + 1)
    r["hand"].append(dict(id=source, card=card, cost=cost))
    base = parent(card)
    for suffix in PAIRS[base]:
        r["allowed"].append(move("play", source, "", base + suffix))


def pick(r):
    return choose(r, {c["card"] for c in r["hand"]}, {})


class HistoricalTests(unittest.TestCase):
    def test_40_parent_ids_and_both_branches(self):
        self.assertEqual(len(set(GAPS)), 40)
        friendly = {"DRG_311b", "JAM_027a", "JAM_027b", "MAW_025b", "SCH_607a"}
        hostile = {"EX1_154a", "EX1_154b", "GDB_851b", "MAW_025a", "ONY_018t2"}
        for card in GAPS:
            r = snapshot()
            add(r, card)
            for m in r["allowed"][2:]:
                branch = m["choose"]
                with self.subTest(card=card, branch=branch):
                    if branch in friendly:
                        m["target"] = "ally"
                    if branch in hostile:
                        m["target"] = "guard"
                    if branch in ("NEW1_008b", "ULD_135b"):
                        m["target"] = "hero"
                    if branch == "TTN_955B":
                        r["hand"].append(dict(id="other", card="spell", cost=2))
                    if branch == "JAM_026a":
                        r["own"]["power"] = {"exhausted": True}
                    if branch == "TTN_940b":
                        r["hand"].append(dict(id="other", card="other", cost=1))
                    options = [END, m]
                    if branch == "YOG_529a":
                        options.append(HIT)
                    if branch=="MAW_025b":
                        options.append(move("attack","ally","guard"))
                    selected = choose(
                        dict(r, allowed=options), {card}, {"spell": {"type": "SPELL"}}
                    )
                    self.assertEqual(selected, m)

    def test_position_effects(self):
        p = Position(6, 1, 3, (Unit(3, 4),), 6)
        self.assertEqual(p.play("YOG_529a", 0), Position(0, 7, 3, p.units, 6))
        self.assertEqual(p.play("YOG_529b", 0), Position(0, 1, 15, p.units, 6))
        self.assertIsNone(p.play("TTN_926a", 7))
        summoned = p.play("TTN_926a", 6)
        self.assertEqual(summoned.units[1:], (Unit(5, 5),) + (Unit(2, 2, True),) * 3)
        self.assertEqual(summoned.spaces, 2)
        self.assertEqual(summoned.play("SW_422b", 0).units[2].attack, 3)
        transformed = p.play("SW_422a", 0).play("TTN_926b", 6)
        self.assertEqual(
            transformed.units, (Unit(3, 4), Unit(5, 5, taunt=True), Unit(5, 5))
        )
        self.assertEqual(
            Position(6, 0, 0, (), 1).play("TTN_926a", 6).units, (Unit(5, 5),)
        )
        self.assertEqual(p.mana, 6)

    def test_historical_snapshots_not_one_counterfactual_line(self):
        r = snapshot()
        add(r, "YOG_529")
        add(r, "SW_422")
        add(r, "TTN_926", 6)
        self.assertEqual(pick(r)["choose"], "YOG_529a")
        r["allowed"].remove(HIT)
        self.assertEqual(pick(r)["choose"], "TTN_926a")
        r["remaining"] = 0
        r["allowed"] = [END, *r["allowed"][3:5]]
        self.assertEqual(pick(r)["choose"], "SW_422a")
        r["allowed"] = [END]
        self.assertIsNone(pick(r))

    def test_armor_after_attack_and_no_waste_at_zero(self):
        r = snapshot()
        add(r, "YOG_529")
        r["allowed"].remove(HIT)
        self.assertEqual(pick(r)["choose"], "YOG_529b")
        self.assertEqual(pick(dict(r, remaining=0)), END)
        r["own"]["hero"]["frozen"] = 1
        r["allowed"].append(HIT)
        self.assertEqual(pick(r)["choose"], "YOG_529b")

    def test_direct_lethal_and_buff_breakpoint(self):
        r = snapshot()
        add(r, "SW_422")
        r["allowed"].append(move("attack", "ally", "enemy"))
        self.assertEqual(pick(r), r["allowed"][-1])
        r["own"]["board"][0]["attack"] = 5
        self.assertEqual(pick(r)["choose"], "SW_422b")

    def test_reduced_policy_checks_attack_and_caches_provenance(self):
        r = snapshot()
        add(r, "YOG_529")
        policy = NativePolicy.__new__(NativePolicy)
        policy.engine, policy.pending = Mock(), None
        policy.engine.request.return_value = HIT
        c = policy.coverage = CardCoverage.__new__(CardCoverage)
        c.cards = {}
        c.inspect = Mock(return_value={"YOG_529"})
        c.report = {"fallbacks": []}
        c.save = Mock()
        for req in (r, dict(r, allowed=list(reversed(r["allowed"])))):
            self.assertEqual(policy.request(req)["choose"], "YOG_529a")
            self.assertIn("非模型", policy.decision_source)
            self.assertIsNone(policy.estimate)
        policy.engine.request.assert_called_once()
        c.save.assert_called_once()
        self.assertEqual(policy.request(dict(r, allowed=[END, HIT])), HIT)
        self.assertEqual(policy.decision_source, "ema1301")
