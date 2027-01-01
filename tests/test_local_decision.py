import importlib.util
import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from local_lab import LAB, Policy, RecommendationParser, replay


def example():
    return json.loads(Path(__file__).with_name("decision_sample.fixture").read_text())[
        0
    ]


def opening():
    r = example()
    r["ui"] = {"phase": "mulligan"}
    s = r["state"]
    s.update(
        is_my_turn=False, game_num_turns_in_play=0, my_total_mana=0, my_last_mana=0
    )
    card = s["my_hand_cards"][0]
    s["my_hand_cards"] = [
        dict(card, entity_id=40 + i, zone_pos=i + 1, card_id=cid, current_cost=cost)
        for i, (cid, cost) in enumerate(
            [
                ("CORE_CS2_029", 4),
                ("CORE_CS2_023", 3),
                ("CORE_CS2_032", 7),
                ("CORE_CS2_024", 2),
                ("GAME_005", 0),
            ]
        )
    ]
    return r


def attack():
    r = example()
    r["state"].update(
        my_hand_cards=[],
        my_minions=[
            {
                "card_id": "CORE_CS2_200",
                "entity_id": 50,
                "cardtype": "MINION",
                "zone_pos": 1,
                "attack": 6,
                "health": 7,
            }
        ],
    )
    r["ui"]["options"][1].update(type="ATTACK", entity_id="50", targets=["2"])
    return r


class DecisionTest(unittest.TestCase):
    def test_default_box_is_independent(self):
        result = replay("box", {"box": example()["box"]}, None)
        self.assertEqual(result.backend, "box_component_json")

    def test_pointer_layout(self):
        p = Mock()
        p.choose.return_value = 2
        r = example()
        del r["box"]
        result = replay("hearthmagician", r, p)
        a = p.choose.call_args.args[0]["Actions"]
        self.assertEqual(
            [(x["SourceTokenIdx"], x["TargetTokenIdx"]) for x in a],
            [(-1, -1), (3, 1), (3, 2)],
        )
        self.assertIn("对方英雄", result.normalized_text)

    def test_incomplete_states(self):
        for changes in (
            {"game_busy": True},
            {"choice": {"shown": True}},
            {"option_id": None},
            {"options": []},
            {"target_mode": True},
        ):
            r = example()
            r["ui"].update(changes)
            with self.assertRaises(ValueError):
                replay("hearthmagician", r, None)

    def test_mulligan_coin(self):
        p = Mock()
        p.choose.side_effect = [0, 1, 1, 0]
        result = replay("hearthmagician", opening(), p)
        self.assertEqual(
            RecommendationParser().parse(result, 0, 0).mulligan_slots, (2, 3)
        )

    def test_cosmetic_coin(self):
        r = opening()
        r["state"]["my_hand_cards"][-1]["card_id"] = "DFT_ALEX_COIN1"
        p = Mock()
        p.choose.return_value = 1
        result = replay("hearthmagician", r, p)
        self.assertEqual(p.choose.call_count, 4)
        self.assertEqual(
            RecommendationParser().parse(result, 0, 0).mulligan_slots, (1, 2, 3, 4)
        )

    def test_unknown_action(self):
        p = Mock()
        p.choose.return_value = -1
        with self.assertRaises(ValueError):
            replay("hearthmagician", attack(), p)

    @unittest.skipUnless(
        (LAB / "weights/ema1301.pt").exists() and importlib.util.find_spec("torch"),
        "local weights and torch required",
    )
    def test_real_policy(self):
        p = Policy()
        for case in (example, attack, opening):
            r = case()
            result = replay("hearthmagician", r, p)
            a = RecommendationParser().parse(
                result, r["state"]["game_num_turns_in_play"], 0
            )
            print(case.__name__, result.normalized_text)
            if case == opening:
                self.assertEqual(a.action.value, "mulligan")
                self.assertTrue(set(a.mulligan_slots) <= {1, 2, 3, 4})
            else:
                self.assertEqual(
                    a.action.value, "attack" if case == attack else "play_card"
                )
                self.assertIn("对方英雄", result.normalized_text)


class ExternalSeatTest(unittest.TestCase):
    def test_score_inverts_only_external_seat(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        from src import decision_panel

        with (
            TemporaryDirectory() as tmp,
            patch.object(decision_panel, "RESULTS", Path(tmp)),
        ):
            rows = [
                {"Winner": 2, "Seat": 1},
                {"Winner": 1, "Seat": 2},
                {"Winner": 0, "Seat": 1},
                {"Winner": -1, "Seat": 2},
            ]
            for name in ("bridge-test", "chef"):
                (Path(tmp) / (name + ".jsonl")).write_text(
                    "\n".join(map(json.dumps, rows))
                )
            result = {r[0]: r[1:5] for r in decision_panel.scores()}
            self.assertEqual(
                result, {"bridge-test": (2, 2, 0, 2), "chef": (2, 0, 2, 2)}
            )

    def test_external_choice_uses_target(self):
        from unittest.mock import patch

        from src import local_duel

        raw = {
            "actions": [
                {"kind": "choice", "source": None, "target": None, "option": i}
                for i in [33, 55]
            ],
            "choice": {
                "cards": [
                    {"entity": i, "id": str(i), "cost": 2, "atk": 1, "health": 1}
                    for i in [33, 55]
                ]
            },
        }
        sample = {
            "State": {"Tokens": [{}, {}], "Dense128": [0] * 128},
            "Actions": [{}, {}],
        }
        policy = Mock()
        policy.choose.return_value = 1
        with (
            patch.object(local_duel, "snapshot", return_value=(None, {})),
            patch.object(local_duel, "project", return_value=(sample, [])),
        ):
            self.assertEqual(local_duel.pick(raw, policy), 1)
        self.assertEqual(sample["Actions"][1]["TargetTokenIdx"], 4)
        self.assertEqual(sample["Actions"][1]["TargetCardId"], "55")
