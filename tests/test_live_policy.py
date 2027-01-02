import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from src.box_component_data import BoxDataUnavailable
from src.live_policy import LiveCapture, normalize_options


class TestLivePolicy(unittest.TestCase):
    def setUp(self):
        data = json.loads(
            Path(__file__).with_name("decision_sample.fixture").read_text()
        )[0]
        self.s = json.loads(
            json.dumps(data["state"]), object_hook=lambda d: SimpleNamespace(**d)
        )
        self.ui = dict(
            data["ui"],
            game_type="GT_CASUAL",
            is_my_turn=True,
            input_enabled=True,
            end_turn_ready=True,
        )
        self.ui["options"][0].update(error="INVALID")
        self.reader = Mock()
        self.reader.snapshot.return_value = self.ui
        matches = Mock()
        self.match = SimpleNamespace(
            match_id="one", phase="player_turn", turn=7, option_id=18
        )
        matches.snapshot.return_value = self.match
        self.p = Mock()
        self.p.choose.return_value = 2
        self.cap = LiveCapture(
            self.p, self.reader, lambda: self.s, lambda: None, matches, Path(".")
        )

    def test_prepare_requires_same_packet_and_unaffordable_regular_play(self):
        from src.local_branches import BranchTargets

        branch = BranchTargets()
        branch.read("id=92")
        branch.read(
            "option 9 type=POWER mainEntity=[id=147 cardId=JAIL_906] error=REQ_ENOUGH_MANA"
        )
        self.s.my_hand_cards = [
            SimpleNamespace(entity_id="147", card_id="JAIL_906", current_cost=9)
        ]
        self.s.my_last_mana = 8
        raw = {"entity_id": "147", "type": "POWER", "error": "NONE", "keyword": ""}

        def kind(packet):
            ui = branch.enrich({"options": [raw], "option_id": packet})
            return normalize_options(self.s, ui)["options"][0]["type"]

        self.assertEqual(kind(92), "PREPARE")
        self.assertEqual(kind(93), "POWER")
        self.s.my_last_mana = 9
        self.assertEqual(kind(92), "POWER")
        raw["keyword"] = "PREPARE_CARD"
        self.assertEqual(kind(93), "PREPARE")
        branch.read("id=93")
        raw["keyword"] = ""
        self.s.my_last_mana = 8
        self.assertEqual(kind(93), "POWER")

    def test_rewind_waits_for_reissued_discovery_without_searching(self):
        from unittest.mock import patch

        self.s.timeline_generation = 0
        self.cap.check_choice_transition(self.s, self.ui, self.match)
        self.s.timeline_generation = 1
        with patch("src.live_policy.time.monotonic", return_value=10) as clock:
            with self.assertRaisesRegex(
                BoxDataUnavailable, "component_option_mismatch"
            ):
                self.cap.capture()
            clock.return_value = 10.2
            self.s.general_choice_id = 3
            self.s.discover_choice_count = 3
            for t in (10.2, 17.0):
                clock.return_value = t
                with self.assertRaisesRegex(
                    BoxDataUnavailable, "component_option_mismatch"
                ):
                    self.cap.capture()
            self.p.choose.assert_not_called()
            self.ui["choice"] = {
                "shown": True,
                "id": 3,
                "cards": [
                    {"card_id": "CORE_EX1_162", "entity_id": "91", "choice_ready": True}
                ],
            }
            self.p.choose.return_value = 0
            self.assertEqual(
                self.cap.capture().payload["data"][0]["card"]["entityId"], "91"
            )
            self.ui["choice"]["shown"] = False
            self.s.discover_choice_count = None
            self.cap.check_choice_transition(self.s, self.ui, self.match)

    def test_assembly_waits_for_matching_buttons_before_search(self):
        card = {"entity_id": "142", "card_id": "MEND_045", "choice_ready": True}
        self.ui["choice"] = {
            "shown": True,
            "display": "Assemble",
            "id": 5,
            "source": 8,
            "cards": [card],
        }
        button = dict(card, index=1, active=True, point={"z": 1})
        self.ui["assemble"] = {
            "shown": True,
            "id": 4,
            "source": 8,
            "target": {"entity_id": "99"},
            "options": [button],
        }
        for index in (4, 5):
            self.ui["assemble"]["id"] = index
            if index == 5:
                self.ui["assemble"]["options"][0]["entity_id"] = "141"
            with self.assertRaisesRegex(
                BoxDataUnavailable, "component_option_mismatch"
            ):
                self.cap.capture()
        self.p.choose.assert_not_called()
        self.assertIsNone(self.cap.last)

    def test_partial_assembly_even_when_both_lists_have_same_length(self):
        from src.live_policy import assembly_view

        card = {"entity_id": "142", "card_id": "MEND_045", "choice_ready": True}
        self.ui["choice"] = {
            "shown": True,
            "display": "Assemble",
            "id": 5,
            "source": 8,
            "cards": [card],
            "entity_ids": ["142", "143"],
        }
        button = dict(card, index=1, active=True, point={"z": 1})
        self.ui["assemble"] = {
            "shown": True,
            "id": 5,
            "source": 8,
            "target": {"entity_id": "99"},
            "options": [button],
        }
        with self.assertRaises(BoxDataUnavailable):
            assembly_view(self.ui)
        self.ui["choice"]["cards"].append(dict(card, entity_id="143"))
        self.ui["assemble"]["options"].append(dict(button, entity_id="143", index=2))
        self.assertTrue(assembly_view(self.ui))
        button["active"] = False
        with self.assertRaises(BoxDataUnavailable):
            assembly_view(self.ui)

    def test_trigger_only_accepts_confirmed_friendly_choices(self):
        self.match.phase = "waiting"
        self.cap.matches.step = self.s.game_step = "MAIN_START_TRIGGERS"
        self.ui["choice"] = {
            "shown": True,
            "id": 14,
            "cards": [{"card_id": "CS2_120", "entity_id": "551", "choice_ready": True}],
        }
        self.p.choose.return_value = 0
        self.ui["is_my_turn"] = False
        with self.assertRaises(BoxDataUnavailable):
            self.cap.capture()
        self.ui["is_my_turn"] = True
        self.ui["choice"]["cards"][0]["choice_ready"] = False
        with self.assertRaises(BoxDataUnavailable):
            self.cap.capture()
        self.ui["choice"]["cards"][0]["choice_ready"] = True
        self.assertEqual(self.cap.capture().payload["data"][0]["actionName"], "choose")
        self.ui["choice"]["shown"] = False
        with self.assertRaises(BoxDataUnavailable):
            self.cap.capture()

    def native_stub(self):
        class Policy:
            def decide_frame(self, state, ui, match):
                return {"actionName": "end_turn"}

        self.cap.policy = Policy()
        self.cap.policy.decide_frame = Mock(wraps=self.cap.policy.decide_frame)
        return self.cap.policy.decide_frame

    def test_rule_origin_suppresses_only_duplicate_log(self):
        from unittest.mock import patch
        self.native_stub()
        self.cap.policy.decision_source = "本地规则（非模型）"
        with patch("builtins.print") as output:
            self.cap.capture()
            self.cap.last = None
            self.cap.capture()
            output.assert_called_once()
            self.assertEqual(output.call_args.args[0],"本地规则（非模型）")
            self.cap.last = None
            self.cap.policy.decision_source = "ema1301"
            self.cap.capture()
            self.assertEqual(output.call_count,2)
            self.assertEqual(output.call_args.args[0],"ema1301")

    def test_transformation_refreshes_both_inputs_before_model(self):
        decide = self.native_stub()
        self.s.my_minions = [SimpleNamespace(entity_id=167, card_id="CS2_tk1")]
        stale = dict(self.ui, board=[{"entity_id": "167", "card_id": "TLC_479"}])
        current = dict(self.ui, board=[{"entity_id": "167", "card_id": "CS2_tk1"}])
        self.reader.snapshot.side_effect = [stale, current, current]
        self.cap.state_supplier = Mock(return_value=self.s)
        self.cap.capture()
        self.assertEqual(self.cap.state_supplier.call_count, 2)
        decide.assert_called_once()
        self.assertEqual(decide.call_args.args[1]["board"], current["board"])

    def test_persistent_conflict_does_not_guess_or_loop(self):
        decide = self.native_stub()
        self.ui["hand"] = [{"entity_id": "40", "card_id": "OTHER"}]
        with self.assertRaisesRegex(BoxDataUnavailable, "component_option_mismatch"):
            self.cap.capture()
        self.assertEqual(self.reader.snapshot.call_count, 2)
        decide.assert_not_called()

    def test_resync_cannot_cross_a_turn(self):
        decide = self.native_stub()
        self.ui["hand"] = [{"entity_id": "40", "card_id": "OTHER"}]
        self.cap.matches.snapshot.side_effect = [
            self.match,
            SimpleNamespace(**{**vars(self.match), "turn": 9}),
        ]
        with self.assertRaises(BoxDataUnavailable):
            self.cap.capture()
        decide.assert_not_called()

    def test_battlecry_from_play_waits_for_choice_instead_of_replaying(self):
        decide = self.native_stub()
        self.s.my_minions = [SimpleNamespace(entity_id=39, card_id="CORE_EDR_004_2026")]
        self.ui["options"].append(
            {
                "type": "POWER",
                "keyword": "BATTLECRY",
                "entity_id": "39",
                "error": "NONE",
            }
        )
        with self.assertRaisesRegex(BoxDataUnavailable, "component_option_mismatch"):
            self.cap.capture()
        decide.assert_not_called()
        card = {"entity_id": "90", "card_id": "TIME_047", "choice_ready": True}
        self.ui["choice"] = {"shown": True, "id": 3, "source": 88, "cards": [card]}
        decide.return_value = {
            "actionName": "choose",
            "card": {"entityId": "90", "cardId": "TIME_047"},
        }
        self.assertEqual(self.cap.capture().payload["data"][0]["actionName"], "choose")
        decide.assert_called_once()

    def test_revalidate_before_execution(self):
        class Policy:
            def decide_frame(self, state, ui, match):
                return {"actionName": "end_turn"}

        self.cap.policy = Policy()
        self.ui["board"] = [{"entity_id": "67", "abilities_used": [0, 0, 0, 0]}]
        changed = dict(
            self.ui, board=[{"entity_id": "67", "abilities_used": [1, 0, 0, 0]}]
        )
        self.reader.snapshot.side_effect = [self.ui, changed]
        with self.assertRaisesRegex(BoxDataUnavailable, "component_option_mismatch"):
            self.cap.capture()
        self.assertIsNone(self.cap.last)

    def test_opponent_observation_requires_same_generation(self):
        class Policy:
            def observe_frame(self, state):
                observed.append(state)

        observed = []
        self.cap.policy = Policy()
        self.cap.match = "one"
        self.cap.generation = 1
        self.cap.observe_frame(SimpleNamespace(game_generation=2))
        self.assertEqual(observed, [])
        self.cap.last = ("old", {})
        self.cap.observe_frame(SimpleNamespace(game_generation=1))
        self.assertEqual(len(observed), 1)
        self.assertIsNone(self.cap.last)

    def test_cache(self):
        self.assertIn("对方英雄", self.cap.capture().instruction)
        self.cap.capture()
        self.p.choose.assert_called_once()

    def test_ranked(self):
        self.ui["game_type"] = "GT_RANKED"
        with self.assertRaises(SystemExit):
            self.cap.capture()

    def test_pending_option(self):
        self.ui["option_id"] = 19
        with self.assertRaises(BoxDataUnavailable):
            self.cap.capture()

    def test_no_second_game(self):
        self.cap.capture()
        self.match.match_id = "two"
        with self.assertRaises(SystemExit):
            self.cap.capture()

    def test_attack(self):
        self.ui["options"][1].update(entity_id="1", targets=["2"])
        opts = normalize_options(self.s, self.ui)["options"]
        self.assertEqual([a["type"] for a in opts], ["END_TURN", "ATTACK"])

    def test_choice(self):
        self.ui["choice"] = {
            "shown": True,
            "cards": [{"card_id": f"TEST_{i}", "entity_id": i} for i in range(3)],
        }
        self.assertIn("TEST_2", self.cap.capture().instruction)

    def test_client_keywords(self):
        for keyword in ("BATTLECRY", "TAG_NOT_SET"):
            self.ui["options"][1].update(keyword=keyword)
            options = normalize_options(self.s, self.ui)["options"]
            self.assertEqual([o["type"] for o in options], ["END_TURN", "POWER"])
            self.assertEqual(options[1]["keyword"], "")

    def test_do_not_force_end(self):
        self.ui["options"][1].update(keyword="UNSUPPORTED")
        with self.assertRaises(ValueError):
            normalize_options(self.s, self.ui)
