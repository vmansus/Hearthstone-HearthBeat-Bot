import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src.decision_sources import LOCAL, LocalReader, StartupDependencyError, preflight
from src.live_policy import normalize_options
from src.local_decision import decide, project
from src.parser.recommendation_parser import RecommendationParser


class TestDecisionSources(unittest.TestCase):
    def setUp(self):
        sample = json.loads(
            Path(__file__).with_name("decision_sample.fixture").read_text()
        )[0]
        self.s = json.loads(
            json.dumps(sample["state"]), object_hook=lambda d: SimpleNamespace(**d)
        )
        self.ui = sample["ui"]
        self.ui["end_turn_ready"] = True
        self.card = self.s.my_hand_cards[0]
        self.opt = self.ui["options"][1]

    def check_action(self, number, kind):
        ui = normalize_options(self.s, self.ui)
        sample, actions = project(self.s, ui)
        self.assertEqual(sample["Actions"][-1]["ActionType"], number)
        self.assertEqual(actions[-1]["actionName"], kind)
        policy = Mock()
        policy.choose.return_value = len(actions) - 1
        ev = decide(LOCAL, state=self.s, ui=ui, policy=policy)
        self.assertEqual(ev.component_action["actionName"], kind)
        RecommendationParser().parse(ev, 7, 1)
        return sample["Actions"][-1], actions[-1]

    def test_hand_and_spell_targets(self):
        self.assertEqual(self.check_action(0, "play_special")[0]["TargetTokenIdx"], 2)
        for typ, kind in [
            ("MINION", "play_minion"),
            ("WEAPON", "play_weapon"),
            ("HERO", "play_hero"),
            ("LOCATION", "play_location"),
        ]:
            self.opt.update(keyword="TAG_NOT_SET", targets=[])
            self.card.cardtype = typ
            self.check_action(0, kind)

    def test_attacks_and_power(self):
        self.opt.update(entity_id="1", targets=["2"])
        self.check_action(2, "hero_attack")
        self.s.my_hero_power = self.card
        self.s.my_hand_cards = []
        self.opt.update(entity_id="40", keyword="HERO_POWER")
        self.check_action(3, "hero_skill")
        self.s.my_hero_power = None
        self.s.my_minions = [self.card]
        self.card.cardtype = "MINION"
        self.opt.update(keyword="TAG_NOT_SET")
        self.check_action(1, "minion_attack")
        self.opt.update(keyword="OLD_GOD", targets=[])
        self.check_action(6, "common_action")
        self.s.my_minions = []
        self.s.my_locations = [self.card]
        self.card.cardtype = "LOCATION"
        self.opt.update(keyword="LOCATION", targets=["2"])
        self.check_action(8, "location_power")

    def test_trade_prepare(self):
        for keyword, num, kind in (
            ("TRADEABLE", 7, "trade"),
            ("PREPARE", 9, "prepare"),
        ):
            self.opt.update(keyword=keyword, targets=["40"])
            self.assertFalse(self.check_action(num, kind)[0]["HasTarget"])

    def test_branch_index_not_renumbered(self):
        self.opt.update(
            keyword="CHOOSE_ONE",
            targets=[],
            subs=[
                {"error": "INVALID"},
                {"error": "NONE", "entity_id": 51, "card_id": "TEST_051"},
            ],
        )
        a, r = self.check_action(0, "play_special")
        self.assertEqual((a["ChooseOne"], r["subOption"]["cardId"]), (2, "TEST_051"))

    def test_forge_is_bound_to_explicit_hand_action(self):
        from src.native_decision import candidates
        self.opt.update(keyword='FORGE', targets=[], subs=[])
        options = normalize_options(self.s, self.ui)
        self.assertEqual(options['options'][-1]['type'], 'FORGE')
        moves = candidates(self.s, options)
        self.assertIn('forge', [m['actionName'] for m in moves.values()])

    def test_unknown_mechanic_not_guessed(self):
        for keyword in ("FORGE", "TITAN", "LAUNCH_STARSHIP", "-1584554832"):
            self.opt.update(keyword=keyword)
            with self.assertRaises(ValueError):
                normalize_options(self.s, self.ui)

    def test_end_turn_requires_ui(self):
        self.ui["options"] = self.ui["options"][:1]
        self.ui["options"][0]["error"] = "INVALID"
        self.check_action(5, "end_turn")
        self.ui["end_turn_ready"] = False
        self.assertFalse(normalize_options(self.s, self.ui)["options"])

    def test_dependencies_never_cross_over(self):
        with patch(
            "src.startup_dependencies.component_box_pid", return_value=9
        ) as check:
            with self.assertRaises(StartupDependencyError):
                preflight(LOCAL, Path("missing-local-ai"))
            check.assert_not_called()
            for mode in ("component", "ocr"):
                self.assertEqual(preflight(mode, Path(".")), 9)
            self.assertEqual(check.call_count, 2)

    def test_second_game_invalidates_cache(self):
        from src.live_policy import LiveCapture

        matches = Mock()
        matches.snapshot.return_value = SimpleNamespace(
            match_id="one", phase="player_turn", turn=7, option_id=18
        )
        reader = Mock()
        reader.snapshot.return_value = dict(
            self.ui, is_my_turn=True, input_enabled=True
        )
        p = Mock()
        p.choose.return_value = 2
        cap = LiveCapture(p, reader, lambda: self.s, lambda: None, matches, Path("."))
        cap.single_game = False
        ev = LocalReader().read_frame(cap.capture(), None)
        self.assertEqual(ev.backend, LOCAL)
        matches.snapshot.return_value.match_id = "two"
        cap.capture()
        self.assertEqual(p.choose.call_count, 2)

    @unittest.skipUnless(
        Path(".local-lab/live/_internal/local_ai/manifest.json").exists(),
        "requires local CPU bundle",
    )
    def test_bundled_policy_matches_box_target_without_collector(self):
        from local_lab import replay
        from src.decision_sources import create_source

        root = Path(".local-lab/live").resolve()
        record = json.loads(
            Path(__file__).with_name("decision_sample.fixture").read_text()
        )[0]
        reader = Mock()
        self.opt["keyword"] = "TAG_NOT_SET"
        reader.snapshot.return_value = dict(
            self.ui, is_my_turn=True, input_enabled=True
        )
        parser = RecommendationParser()
        with patch(
            "src.startup_dependencies.component_box_pid", side_effect=AssertionError
        ):
            local = create_source(
                LOCAL,
                backend=None,
                config=None,
                parser=parser,
                isolated=True,
                read_window=lambda: None,
                read_ui=lambda: reader,
                state=lambda: self.s,
                logs=root / "log",
                root=root,
            )
            try:
                pool = json.loads(
                    (
                        root
                        / "_internal/local_ai/exp/decks/ladder-3722/mix-20261228b/decks.json"
                    ).read_text()
                )
                local.capture.policy.deck = pool["Burn Mage #1"]
                local.capture.policy.match = "fixture"
                heroes = patch(
                    "src.native_decision.hero_classes",
                    return_value={"HERO_09": "PRIEST"},
                )
                heroes.start()
                self.addCleanup(heroes.stop)
                local.capture.matches = Mock()
                local.capture.matches.snapshot.return_value = SimpleNamespace(
                    match_id="fixture", phase="player_turn", turn=7, option_id=18
                )
                result = local.reader.read(local.capture.capture, None)
                box = replay("box", record, None)
                self.assertEqual(result.normalized_text, box.normalized_text)
                self.assertEqual(
                    result.component_action["opp-target-hero"]["entityId"], 2
                )
                self.assertEqual(
                    result.component_action["card"], box.component_action["card"]
                )
                parser.parse(result, 7, 1)
            finally:
                local.capture.policy.close()
