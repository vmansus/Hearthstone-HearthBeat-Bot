import json
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

from src.live_policy import normalize_options
from src.native_decision import native_decide
from src.native_service import NativeEngine

ROOT = Path(__file__).resolve().parents[1] / ".local-lab/live"
AI = ROOT / "_internal/local_ai"
DECKS = [
    "Chef Druid #1",
    "Void C'Thun DH #2",
    "Harold C'Thun Warlock #1",
    "Harold Warlock #1",
    "Hybrid Warrior #1",
]


def fixture():
    record = json.loads(
        Path(__file__).with_name("decision_sample.fixture").read_text()
    )[0]
    state = json.loads(json.dumps(record["state"]), object_hook=lambda d: NS(**d))
    return state, normalize_options(state, dict(record["ui"], end_turn_ready=True))


class MappingTest(unittest.TestCase):
    def test_plan_rejection_does_not_always_run_search(self):
        from src.decision_metrics import snapshot
        from src.native_decision import NativePolicy
        policy = NativePolicy.__new__(NativePolicy)
        policy.pending = policy.rate_enabled = policy.coverage = None
        policy.engine = Mock()
        match = "plan-rejection-counters"
        for i, via in enumerate(("single", "search", "reuse")):
            policy.engine.request.return_value = dict(
                kind="end", via=via, diagnostics=dict(rejected=via != "reuse", reused=via == "reuse")
            )
            packet = dict(matchId=match, optionId=str(i+1), allowed=[dict(kind="end")])
            policy.request(packet)
            policy.request(packet)
        stats = snapshot(match, "hearthmagician")
        self.assertEqual(stats["rejected"], 2)
        for key in ("rejected_single", "rejected_search", "searches", "reused"):
            self.assertEqual(stats[key], 1)

    def test_granted_rush_only_restores_live_attacker(self):
        state, ui = fixture()
        state.my_minions = [
            NS(
                entity_id=n,
                zone_pos=i,
                card_id="JAIL_EVENT_100",
                attack=6,
                max_health=5,
                cardtype="MINION",
                exhausted=1,
                rush=1,
                num_turns_in_play=0,
            )
            for i, n in enumerate((21, 22), 1)
        ]
        state.oppo_minions = [
            NS(entity_id=n, zone_pos=i, card_id="BE_013t5", taunt=1, cardtype="MINION")
            for i, n in enumerate((101, 102), 1)
        ]
        ui["options"] = [
            {"type": "END_TURN"},
            {"type": "ATTACK", "entity_id": "21", "targets": ["101", "102"]},
        ]
        engine = Mock()
        engine.request.return_value = {
            "kind": "attack",
            "source": "21",
            "target": "102",
            "choose": "",
        }
        out = native_decide(engine, state, ui, "test", "WARLOCK")
        self.assertEqual(out["opp-target"]["entityId"], 102)
        req = engine.request.call_args.args[0]
        self.assertEqual([m["exhausted"] for m in req["own"]["board"]], [False, True])
        self.assertEqual(state.my_minions[0].exhausted, 1)
        ui["options"] = ui["options"][:1]
        engine.request.return_value = {
            "kind": "end",
            "source": "",
            "target": "",
            "choose": "",
        }
        native_decide(engine, state, ui, "test", "WARLOCK")
        self.assertTrue(
            engine.request.call_args.args[0]["own"]["board"][0]["exhausted"]
        )

    def test_assembly_uses_attribute_entity_not_duplicate_card_id(self):
        state, ui = fixture()
        cards = [{"entity_id": str(i), "card_id": "BE_996"} for i in (102, 103)]
        ui["choice"] = {
            "shown": True,
            "display": "Assemble",
            "id": 4,
            "source": 60,
            "cards": cards,
        }
        ui["assemble"] = {
            "shown": True,
            "id": 4,
            "source": 60,
            "options": [dict(cards[1], index=4), dict(cards[0], index=3)],
        }
        engine = Mock()
        engine.request.return_value = {"kind": "choice", "selected": ["102"]}
        action = native_decide(engine, state, ui, "deck", "WARRIOR")
        self.assertEqual(
            action,
            {
                "actionName": "assemble",
                "target": {"entityId": "102", "cardId": "BE_996", "ZONE_POSITION": 3},
            },
        )
        ui["assemble"]["id"] = 5
        with self.assertRaisesRegex(ValueError, "assemble_context_changed"):
            native_decide(engine, state, ui, "deck", "WARRIOR")

    def test_skin_removed_before_first_request_and_preserves_payload(self):
        import base64
        from unittest.mock import patch

        from src.native_decision import NativePolicy

        tail = b"\x02\xdd\xd8\x01\x00\x01"
        code = base64.b64encode(b"\x00\x01\x02\x01\x9e\xd9\x07" + tail).decode()
        deck = NS(code=code, mode="standard", deck_id="7", hero_class="DRUID")
        policy = NativePolicy.__new__(NativePolicy)
        policy.logs = None
        policy.engine = Mock()
        with (
            patch("src.native_decision.read_decks", return_value=[deck]),
            patch(
                "src.native_decision.hero_defaults", return_value=({"DRUID": 274}, {})
            ),
        ):
            policy.bind_deck("主厨德", "7")
        self.assertEqual(
            base64.b64decode(policy.deck), b"\x00\x01\x02\x01\x92\x02" + tail
        )
        self.assertEqual(deck.code, code)
        policy.engine.request.assert_called_once_with(
            {"deck": policy.deck, "validate": True}
        )

    def test_portrait_only_changes_in_model(self):
        from unittest.mock import patch

        from src.native_decision import model_events, model_id, piece, ref

        hero = NS(card_id="HERO_06bj", entity_id=42, zone_pos=0, armor=7)
        with patch(
            "src.native_decision.hero_defaults",
            return_value=({}, {"HERO_06bj": "HERO_06"}),
        ):
            self.assertEqual(piece(hero)["card"], "HERO_06")
            self.assertEqual(piece(hero)["armor"], 7)
            self.assertEqual(ref(hero)["cardId"], "HERO_06bj")
            self.assertEqual(model_id("HERO_06bp"), "HERO_06bp")
            self.assertEqual(model_id("ICC_832"), "ICC_832")
            state = NS(public_moves=[{"card": "HERO_06bj"}])
            self.assertEqual(model_events(state)[0]["card"], "HERO_06")

    def test_jade_art_variants_preserve_live_entity_and_stats(self):
        from src.native_decision import model_id, piece, ref

        for suffix in ("01", "04", "07", "20"):
            card = NS(
                card_id="JAIL_504tt" + suffix, attack=12, entity_id=81, zone_pos=3
            )
            self.assertEqual(piece(card)["card"], "CFM_712_t" + suffix)
            self.assertEqual(piece(card)["attack"], 12)
            self.assertEqual(ref(card)["cardId"], card.card_id)
            self.assertEqual(ref(card)["entityId"], 81)
        self.assertEqual(model_id("JAIL_504t"), "JAIL_504t")

    def test_inference_device_fallback(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch

        from src.native_service import StartupDependencyError, inference_server

        with TemporaryDirectory() as temp, patch("src.native_service.Child") as child, patch(
            "src.cuda_runtime.installed", return_value=None
        ):
            root = Path(temp)
            ckpt = root / "weights.pt"
            cpu = Mock()
            cpu.expect.return_value = "1234"
            child.return_value = cpu
            self.assertEqual(inference_server(root, ckpt, "auto"), (cpu, 1234, "cpu"))
            cuda = root / "cuda/torch/lib/torch_cuda.dll"
            cuda.parent.mkdir(parents=True)
            cuda.touch()
            failed = Mock()
            failed.expect.side_effect = StartupDependencyError("unavailable")
            child.side_effect = [failed, cpu, failed, cpu]
            with self.assertLogs("src.native_service", level="WARNING"):
                self.assertEqual(
                    inference_server(root, ckpt, "auto"), (cpu, 1234, "cpu")
                )
            failed.close.assert_called_once()
            self.assertIn("cuda", child.call_args_list[-2].args[1])
            self.assertNotIn("-c", child.call_args.args[1])
            with self.assertRaises(StartupDependencyError):
                inference_server(root, ckpt, "cuda")
            self.assertEqual(inference_server(root, ckpt, "cpu"), (cpu, 1234, "cpu"))

    def test_unknown_profile_fails_before_starting_engine(self):
        with self.assertRaisesRegex(ValueError, "profile"):
            NativeEngine(ROOT, profile="unknown")

    def test_cosmetic_coin_preserves_client_identity(self):
        from unittest.mock import patch

        from src.native_decision import piece, ref

        card = NS(entity_id=99, card_id="TOY_COIN1", zone_pos=3)
        with patch("src.native_decision.coin_ids", return_value={"TOY_COIN1"}):
            self.assertEqual(piece(card)["card"], "GAME_005")
            self.assertEqual(ref(card)["cardId"], "TOY_COIN1")
            card.card_id = "OTHER_COIN"
            self.assertEqual(piece(card)["card"], "OTHER_COIN")

    def test_opening_failure_backoff_only_for_identical_input(self):
        from unittest.mock import patch

        from src.native_decision import NativePolicy

        policy = NativePolicy.__new__(NativePolicy)
        policy.engine, policy.pending = Mock(), None
        policy.engine.request.side_effect = ValueError("opening_size_mismatch")
        request = {"mulligan": True, "matchId": "a"}
        with patch("src.native_decision.time.monotonic") as clock:
            for now, calls in [(0, 1), (0.5, 1), (1, 2)]:
                clock.return_value = now
                with self.assertRaisesRegex(ValueError, "opening_size"):
                    policy.request(request)
                self.assertEqual(policy.engine.request.call_count, calls)
            policy.engine.request.side_effect = None
            policy.engine.request.return_value = {"kind": "keep"}
            self.assertEqual(policy.request(dict(request, hand=[1]))["kind"], "keep")

    def test_pending_attack_survives_option_reordering_only(self):
        from src.native_decision import NativePolicy

        policy = NativePolicy.__new__(NativePolicy)
        policy.engine, policy.pending = Mock(), None
        attack = dict(kind="attack", source="111", target="20", choose="")
        end = dict(kind="end", source="", target="", choose="")
        policy.engine.request.side_effect = [attack, end, end, end]
        req = dict(matchId="a", turn=13, optionId="43", allowed=[attack, end])
        self.assertEqual(policy.request(req), attack)
        self.assertEqual(policy.request(dict(req, allowed=[end, attack])), attack)
        self.assertEqual(policy.request(dict(req, events=[{"type": "ATTACK"}])), end)
        self.assertEqual(policy.request(dict(req, allowed=[end])), end)
        self.assertEqual(policy.request(dict(req, optionId="44")), end)
        self.assertEqual(policy.engine.request.call_count, 4)

    def test_recheck_identical_input_only(self):
        from src.native_decision import NativePolicy

        policy = NativePolicy.__new__(NativePolicy)
        policy.engine, policy.pending = Mock(), None
        policy.engine.request.return_value = {"kind": "end"}
        req = {"matchId": "a", "optionId": "10", "allowed": [{"target": "11"}]}
        policy.request(req)
        policy.request(req)
        self.assertEqual(policy.engine.request.call_count, 1)
        req["allowed"][0]["target"] = "12"
        policy.request(req)
        policy.request(dict(req, matchId="b"))
        policy.request(dict(req, matchId="b", optionId="11"))
        self.assertEqual(policy.engine.request.call_count, 4)

    def test_bridge_to_executor(self):
        from dataclasses import replace
        from unittest.mock import patch

        from src.box_component_data import action_text
        from src.game_state.recommendation_adapter import adapt_action
        from src.native_decision import candidates
        from src.parser.recommendation_parser import RecommendationParser

        s, _ = fixture()
        s.my_hand_cards.append(
            NS(cardtype="MINION", card_id="CS2_182", zone_pos=2, entity_id=41)
        )
        s.my_locations = [
            NS(cardtype="LOCATION", card_id="JAIL_511", zone_pos=1, entity_id=42)
        ]
        s.my_minions = [
            NS(cardtype="MINION", card_id="BE_013", zone_pos=2, entity_id=43)
        ]
        s.my_hero_power = NS(
            cardtype="HERO_POWER", card_id="HERO_08bp", zone_pos=0, entity_id=44
        )
        s.my_hero.cardtype = "HERO"
        for typ, source, target, name in [
            ("TRADE", 40, None, "trade"),
            ("PREPARE", 40, None, "prepare"),
            ("POWER", 40, 41, "play_special"),
            ("POWER", 41, 2, "play_minion"),
            ("POWER", 42, 2, "location_power"),
            ("OLD_GOD", 43, None, "common_action"),
            ("ATTACK", 43, 2, "minion_attack"),
            ("ATTACK", 1, 2, "hero_attack"),
            ("POWER", 44, 2, "hero_skill"),
            ("END_TURN", 0, None, "end_turn"),
        ]:
            with self.subTest(name=name):
                opt = {
                    "type": typ,
                    "entity_id": source,
                    "targets": [target] if target else [],
                }
                (action,) = candidates(s, {"options": [opt]}).values()
                self.assertEqual(action["actionName"], name)
                text = action_text({"status": 2, "data": [action]})
                parsed = RecommendationParser().parse(
                    NS(normalized_text=text, frame_id="x", confidence=1), 7, 1
                )
                if name == "end_turn":
                    self.assertEqual(text, "结束回合")
                    continue
                with patch(
                    "src.component_targets.hand_target_profile", return_value=None
                ):
                    adapted = adapt_action(replace(parsed, component_action=action), s)
                if target:
                    self.assertEqual(adapted.target_entity_id, target)
                if target == 41:
                    self.assertEqual(adapted.manual_action.target.kind, "hand")

    def test_location_slot(self):
        from src.box_component_data import action_text
        from src.game_state.recommendation_adapter import adapt_action
        from src.parser.recommendation_parser import RecommendationParser

        s, ui = fixture()
        s.my_hand_cards[0].cardtype = "LOCATION"
        s.my_minions = [
            NS(zone_pos=1, entity_id=22, card_id="CS2_182", cardtype="MINION")
        ]
        ui["options"][1]["targets"] = []
        eng = Mock()
        eng.request.return_value = {
            "kind": "play",
            "source": "40",
            "target": "",
            "choose": "",
            "slot": 0,
        }
        out = native_decide(eng, s, ui, "test", "PRIEST")
        text = action_text({"status": 2, "data": [out]})
        parsed = RecommendationParser().parse(
            NS(normalized_text=text, frame_id="x", confidence=1), 7, 1
        )
        self.assertEqual(adapt_action(parsed, s).manual_action.gap_index, 0)

    def test_wrong_target_not_executed(self):
        s, ui = fixture()
        eng = Mock()
        eng.request.return_value = {
            "kind": "play",
            "source": "40",
            "target": "999",
            "choose": "",
        }
        with self.assertRaises(KeyError):
            native_decide(eng, s, ui, "test", "PRIEST")

    def test_invalid_keep_not_executed(self):
        s, _ui = fixture()
        s.my_hand_cards = [
            NS(zone_pos=i, entity_id=i + 10, card_id="x") for i in range(1, 4)
        ]
        eng = Mock()
        eng.request.return_value = {"kind": "keep", "selected": ["0"]}
        with self.assertRaises(ValueError):
            native_decide(eng, s, {"phase": "mulligan"}, "test", "PRIEST")


@unittest.skipUnless(
    (AI / "engine/Experiment.exe").is_file(), "local simulator required"
)
class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pool = json.loads(
            (AI / "exp/decks/ladder-3722/mix-20261228b/decks.json").read_text()
        )
        cls.engine = NativeEngine(ROOT, profile="legend")
        cls.addClassCleanup(cls.engine.close)

    def warlock_frame(self, name):
        state, ui = fixture()
        state.game_num_turns_in_play = 8
        state.my_total_mana = state.my_last_mana = 4
        state.oppo_hero.health = 30
        state.my_hero.card_id = "HERO_07bd"
        state.my_hero_power = NS(card_id="HERO_07bdhp", entity_id=61, current_cost=2)
        result = []

        def capture(data):
            result.append(data)
            return {"kind": "end", "source": "", "target": "", "choose": ""}

        ui["options"] = ui["options"][:1]
        native_decide(
            NS(request=capture), state, ui, self.pool[DECKS[1]], "PRIEST", name
        )
        return result[0]

    def test_historical_guardian_and_ray_effects(self):
        frame = self.warlock_frame("guardian-and-ray")
        frame.update(verifyBranches=True, remaining=8, mana=8, turn=16)
        frame["own"]["board"] = []
        frame["enemy"]["board"] = [
            dict(id=i, card="JAIL_507", attack=4, maxHp=8, damage=0) for i in ("70","71")
        ]
        frame["hand"] = [
            {"id":"51", "card":"DEEP_027", "cost":3},
            {"id":"52", "card":"GDB_851", "cost":1},
            {"id":"53", "card":"EX1_178", "cost":6},
        ]
        frame["allowed"] = [
            dict(kind="play",source=source,target=target,choose=branch)
            for source,target,branch in [
                ("51","","DEEP_027a"), ("51","","DEEP_027b"),
                ("52","","GDB_851a"), ("52","70","GDB_851b"), ("52","71","GDB_851b")
            ]
        ] + [dict(kind="end",source="",target="",choose="")]
        diag=self.engine.request(frame)["diagnostics"]
        self.assertEqual(diag["unmatched"], [])
        self.assertEqual(len(diag["verified"]), 5)

    def test_historical_druid_branch_effects(self):
        frame = self.warlock_frame("historical-effects")
        frame.update(verifyBranches=True, remaining=8, mana=8, turn=16)
        frame["own"]["board"] = []
        frame["enemy"]["board"] = []
        frame["hand"] = [
            {"id": "161", "card": "DMF_061", "cost": 2},
            {"id": "162", "card": "TTN_955", "cost": 1},
            {"id": "163", "card": "RLK_654", "cost": 5},
        ]
        frame["allowed"] = [
            dict(kind="play", source=c["id"], target="", choose=c["card"] + suffix)
            for c in frame["hand"]
            for suffix in ("AB" if c["card"] == "TTN_955" else "ab")
        ] + [dict(kind="end", source="", target="", choose="")]
        diag = self.engine.request(frame)["diagnostics"]
        self.assertEqual(diag["unmatched"], [])
        self.assertEqual(len(diag["verified"]), 6)

    def test_discovery_and_keep_between_option_packets(self):
        frame = self.warlock_frame("gift-keep")
        frame.update(remaining=8, mana=8, turn=16, optionId="59", events=[], picks=[])
        frame["own"]["board"] = []
        frame["enemy"]["board"] = []
        frame["hand"] = [dict(id="18", card="CORE_EDR_004_2026", cost=3)]
        frame["allowed"] = [dict(kind="play", source="18", target="", choose="")]
        session = self.engine.request(frame)["diagnostics"]["sessionId"]
        frame.update(remaining=5, optionId="60",
            events=[dict(seq=1, turn=16, mine=True, type="PLAY", source="18", target="",
                         card="CORE_EDR_004_2026", position=1, cost=3)],
            picks=[dict(seq=2, turn=16, id="180", card="CORE_GIL_623", gift="EDR_100t9"),
                   dict(seq=3, turn=16, id="186", card="TIME_000ta")],
            hand=[dict(id="180", card="CORE_GIL_623", cost=5)],
            allowed=[dict(kind="end", source="", target="", choose="")])
        frame["own"]["board"] = [dict(id="18", card="CORE_EDR_004_2026",
                                      attack=3, maxHp=3, exhausted=True)]
        diag = self.engine.request(frame)["diagnostics"]
        self.assertTrue(diag["advanced"])
        self.assertEqual(diag["sessionId"], session)
        self.assertEqual(diag["resolvedPicks"], 1)
        self.assertIsNone(diag["recovery"])

    def test_logged_branch_effects(self):
        row = self.engine.request({"inspectCards": ["ULD_292"]})["coverage"][0]
        self.assertTrue(row["supported"])
        frame = self.warlock_frame("branch-effects")
        frame.update(verifyBranches=True, remaining=8, mana=8, turn=16)
        frame["own"]["board"] = [
            {
                "id": "191",
                "card": "BE_998",
                "attack": 4,
                "maxHp": 8,
                "damage": 3,
                "tags": {"CANT_BE_TARGETED_BY_SPELLS": 1},
            }
        ]
        frame["enemy"]["board"] = [
            {"id": "89", "card": "CAP_107t", "attack": 1, "maxHp": 1}
        ]
        frame["hand"] = [
            {"id": key, "card": name, "cost": cost}
            for key, name, cost in [
                ("147", "JAIL_906", 9),
                ("97", "JAIL_101", 2),
                ("151", "ULD_292", 4),
                ("28", "EX1_166", 3),
                ("248", "NEW1_008", 6),
            ]
        ]
        frame["allowed"] = [
            {"source": s, "kind": k, "choose": c, "target": t}
            for s, k, c, t in [
                ("147", "prepare", "", ""),
                ("97", "play", "", ""),
                ("151", "play", "ULD_292a", ""),
                ("151", "play", "ULD_292b", ""),
                ("28", "play", "EX1_166a", "191"),
                ("28", "play", "EX1_166b", "191"),
                ("248", "play", "NEW1_008b", "191"),
                ("", "end", "", ""),
            ]
        ]
        diag = self.engine.request(frame)["diagnostics"]
        self.assertEqual(diag["unmatched"], [])
        self.assertEqual(len(diag["verified"]), 7)

    def test_owl_with_frozen_vocabulary_then_continue(self):
        import tempfile

        from src.card_compatibility import CardCoverage
        from src.native_decision import NativePolicy

        p = NativePolicy.__new__(NativePolicy)
        p.engine = self.engine
        p.pending = p.opening_failure = None
        with tempfile.TemporaryDirectory() as directory:
            p.coverage = CardCoverage(self.engine, ROOT, directory, update=False)
            frame = self.warlock_frame("owl-regression")
            p.coverage.deck(frame["deck"])
            self.assertTrue(p.coverage.report["deck"])
            options = ["CS3_037", "TIME_053", "UNG_808"]
            offered = [{"id": str(114 + i), "card": k} for i, k in enumerate(options)]
            selection = p.request(
                dict(
                    frame,
                    offers=offered,
                    choiceSource="38",
                    choiceId="6",
                    optionId=None,
                    allowed=[],
                )
            )
            self.assertIn(selection["selected"][0], {"114", "115", "116"})
            owl = p.coverage.checked["CS3_037"]
            self.assertTrue(owl["extra"] and owl["rush"])
            self.assertFalse(owl["known"])
            self.assertEqual((owl["cost"], owl["attack"], owl["health"]), (1, 2, 1))
            self.assertEqual(set(owl["races"]), {"ELEMENTAL", "BEAST"})
            self.assertEqual(p.request(frame)["kind"], "end")
            self.assertFalse(p.coverage.report["fallbacks"])

    def test_retained_draw_does_not_fill_temporary_hand_gap(self):
        frame = self.warlock_frame("godfrey")
        cards = [
            "JAIL_514",
            "CORE_UNG_205",
            "CATA_725",
            "CORE_CS2_062",
            "GAME_005",
            "CAP_404",
            "TLC_451",
            "JAIL_514",
            "JAIL_511",
            "CORE_CS2_062",
            "CATA_492",
            "CATA_190h",
        ]
        sessions = []
        for step, positions in enumerate(
            [range(9), range(1, 11), [1, 2, 3, 4, 5, 6, 8, 9, 10, 11]]
        ):
            hand = [
                {"id": str(i + 100), "card": cards[i], "cost": 1 if step == 0 else 0}
                for i in positions
            ]
            move = (
                {
                    "kind": "play",
                    "source": str(100 if step == 0 else 107),
                    "target": "",
                    "choose": "",
                }
                if step < 2
                else {"kind": "end", "source": "", "target": "", "choose": ""}
            )
            frame.update(
                hand=hand,
                optionId=str(step + 10),
                remaining=4 if not step else 3,
                allowed=[move],
            )
            d = self.engine.request(frame)["diagnostics"]
            self.assertEqual(d["handIds"], [c["id"] for c in hand])
            sessions.append(d["sessionId"])
        self.assertEqual(len(set(sessions)), 1)

    def test_kazakus_keeps_original_continuation_across_live_offers(self):
        frame = self.warlock_frame("kazakus")
        frame.update(
            hand=[{"id": "70", "card": "CAP_405", "cost": 3}],
            allowed=[{"kind": "play", "source": "70", "target": "", "choose": ""}],
        )
        session = self.engine.request(frame)["diagnostics"]["sessionId"]
        frame.update(hand=[], remaining=1, allowed=[], optionId=None, choiceSource="70")
        for step, group in enumerate(
            [("7", "4", "8"), ("9", "3", "6"), ("b3b", "b2b", "b1b")]
        ):
            frame.update(
                choiceId=str(step + 1),
                offers=[
                    {"id": str(80 + 3 * step + i), "card": "CAP_405t" + c}
                    for i, c in enumerate(group)
                ],
            )
            out = self.engine.request(frame)
            self.assertIn(out["selected"][0], [x["id"] for x in frame["offers"]])
            self.assertEqual(out["diagnostics"]["sessionId"], session)
            self.assertTrue(out["diagnostics"]["advanced"])
            self.assertIn(
                out["diagnostics"]["choiceMode"], ("continued", "synced_offers")
            )

    def test_rogue_guess_respects_real_opening(self):
        for name in DECKS[2:]:
            for count in (3, 4):
                with self.subTest(deck=name, count=count):
                    case = {
                        "deck": self.pool[name],
                        "opponentClass": "ROGUE",
                        "mulligan": True,
                        "hand": [None] * count,
                        "openingCheck": True,
                    }
                    reference = self.engine.request(case)
                    self.assertEqual(len(reference["cards"]), count)
                    s, _ = fixture()
                    s.my_hand_cards = [
                        NS(card_id=card, entity_id=i + 10, zone_pos=i + 1)
                        for i, card in enumerate(reference["cards"])
                    ]
                    action = native_decide(
                        self.engine, s, {"phase": "mulligan"}, self.pool[name], "ROGUE"
                    )
                    self.assertEqual(
                        [c["entityId"] for c in action["card"]],
                        [i + 10 for i in range(count) if i not in reference["keep"]],
                    )

    def test_original_and_imported_mulligan(self):
        for name in DECKS:
            deck = self.pool[name]
            self.assertTrue(
                self.engine.request({"deck": deck, "validate": True})["valid"]
            )
            for count in (3, 4):
                with self.subTest(deck=name, count=count):
                    case = {
                        "deck": deck,
                        "opponentClass": "PRIEST",
                        "mulligan": True,
                        "hand": [None] * count,
                        "openingCheck": True,
                    }
                    expected = self.engine.request(case)
                    s, _ = fixture()
                    s.my_hand_cards = [
                        NS(card_id=card, entity_id=i + 10, zone_pos=i + 1)
                        for i, card in enumerate(expected["cards"])
                    ]
                    self.assertEqual(len(s.my_hand_cards), count)
                    out = native_decide(
                        self.engine, s, {"phase": "mulligan"}, deck, "PRIEST"
                    )
                    self.assertEqual(
                        [c["entityId"] for c in out["card"]],
                        [i + 10 for i in range(count) if i not in expected["keep"]],
                    )

    def test_fast_profile_policy_and_lethal(self):
        engine = NativeEngine(ROOT, profile="fast")
        self.addCleanup(engine.close)
        s, ui = fixture()
        replies = []

        def observe(data):
            value = engine.request(data)
            replies.append(value)
            return value

        for hp in (27, 1, 6):
            s.oppo_hero.health = hp
            if hp == 6:
                s.my_hand_cards = []
                s.my_minions = [
                    NS(
                        card_id="CS2_182",
                        entity_id=33,
                        zone_pos=1,
                        max_health=5,
                        attack=7,
                        cardtype="MINION",
                    )
                ]
                ui["options"][1].update(type="ATTACK", entity_id="33", targets=["2"])
            result = native_decide(
                NS(request=observe), s, ui, self.pool["Burn Mage #1"], "PRIEST"
            )
            self.assertEqual(replies[-1]["diagnostics"]["profile"], "fast")
            if hp == 27:
                self.assertEqual(replies[-1]["via"], "policy")
            else:
                self.assertEqual(result["opp-target-hero"]["entityId"], 2)
                if hp == 6:
                    self.assertEqual(replies[-1]["via"], "lethal")
            self.assertEqual(replies[-1]["replyDraws"], 0)

    def test_full_search_and_lethal(self):
        s, ui = fixture()
        s.oppo_hero.health = 27
        replies = []

        def observe(data):
            value = self.engine.request(data)
            replies.append(value)
            return value

        spy = NS(request=observe)
        deck = self.pool["Burn Mage #1"]
        native_decide(spy, s, ui, deck, "PRIEST")
        self.assertEqual(replies[-1]["via"], "search")
        self.assertEqual(replies[-1]["replyDraws"], 16)
        s.oppo_hero.health = 6
        s.my_hand_cards = []
        s.my_minions = [
            NS(
                card_id="CS2_182",
                entity_id=33,
                zone_pos=1,
                max_health=5,
                attack=7,
                cardtype="MINION",
            )
        ]
        ui["options"][1].update(type="ATTACK", entity_id="33", targets=["2"])
        result = native_decide(spy, s, ui, deck, "PRIEST")
        self.assertEqual(result["actionName"], "minion_attack")
        self.assertEqual(result["opp-target-hero"]["entityId"], 2)
        ui["choice"] = {
            "shown": True,
            "cards": [
                {"entity_id": 50 + n, "card_id": cid}
                for n, cid in enumerate(["CS2_182", "CORE_CS2_029", "CS2_120"])
            ],
        }
        result = native_decide(spy, s, ui, deck, "PRIEST")
        self.assertEqual(result["actionName"], "choose")
        self.assertIn(result["card"]["entityId"], [50, 51, 52])

    def test_herald_counter(self):
        s, ui = fixture()
        s.player_progress = {
            "my": {"HERALD_COLOSSAL_AMOUNT": 3, "HERALD_COLOSSAL_CLASS": 9}
        }
        s.my_hand_cards = []
        ui["options"] = ui["options"][:1]

        def observe(request):
            result = self.engine.request(request)
            self.assertEqual(result["diagnostics"]["herald"], 3)
            return result

        native_decide(NS(request=observe), s, ui, self.pool[DECKS[2]], "PRIEST")

    def test_old_god_uses_remaining_skills(self):
        s, ui = fixture()
        s.my_hand_cards = []
        s.my_minions = [
            NS(
                entity_id=200,
                card_id="BE_013",
                zone_pos=1,
                cardtype="MINION",
                attack=8,
                max_health=8,
                num_turns_in_play=2,
            )
        ]
        ui["board"] = [
            {"entity_id": "200", "old_god": 1, "abilities_used": [1, 0, 0, 0]}
        ]
        ui["choice"] = {
            "shown": True,
            "source": 200,
            "cards": [
                {"entity_id": str(i + 50), "card_id": "BE_013t" + str(i)}
                for i in (2, 3, 4)
            ],
        }
        with unittest.mock.patch.object(
            self.engine, "request", wraps=self.engine.request
        ) as wrapped:
            diagnostics = []

            def observe(request):
                out = wrapped(request)
                diagnostics.append(out["diagnostics"])
                return out

            result = native_decide(
                NS(request=observe), s, ui, self.pool[DECKS[2]], "PRIEST"
            )
            self.assertEqual(diagnostics[0]["choiceMode"], "old_god")
            self.assertIn(result["card"]["entityId"], ("52", "53", "54"))
            ui["choice"]["cards"].pop()
            with self.assertRaisesRegex(ValueError, "old_god_choice_mismatch"):
                native_decide(self.engine, s, ui, self.pool[DECKS[2]], "PRIEST")

    def test_spiderling_attack_is_not_added_twice(self):
        frame = self.warlock_frame("spiderling-attack")
        frame.update(deck=self.pool[DECKS[0]], mana=1, remaining=1, turn=1, optionId="1")
        own, enemy = frame["own"], frame["enemy"]
        own["hero"].update(card="HERO_06", attack=0, exhausted=False)
        own["power"].update(card="HERO_06bp", cost=2)
        own["board"] = enemy["board"] = []
        enemy["hero"].update(maxHp=30, damage=29, armor=0)
        frame["hand"] = [dict(id="51", card="JAIL_202", cost=1, attack=3, maxHp=4)]
        frame["allowed"] = [dict(kind="play", source="51", target="", choose="")]
        self.assertEqual(self.engine.request(frame)["kind"], "play")
        own["board"] = [dict(frame["hand"][0], turns=0, exhausted=True)]
        own["hero"]["attack"] = 1
        frame.update(hand=[], remaining=0, optionId="2")
        frame["allowed"] = [
            dict(kind="attack", source=own["hero"]["id"], target=enemy["hero"]["id"], choose=""),
            dict(kind="end", source="", target="", choose=""),
        ]
        result = self.engine.request(frame)
        self.assertTrue(result["diagnostics"]["advanced"])
        self.assertEqual(result["diagnostics"]["heroAttack"], 1)
        self.assertEqual(result["kind"], "attack")

        # A snapshot can arrive without a simulated play (e.g. after a rewind).
        frame.update(matchId="spiderling-import", optionId="3")
        self.assertEqual(self.engine.request(frame)["diagnostics"]["heroAttack"], 1)
        own["board"] = []
        own["hero"]["attack"] = 0
        frame.update(optionId="4", allowed=frame["allowed"][1:])
        self.assertEqual(self.engine.request(frame)["diagnostics"]["heroAttack"], 0)

    def test_strict_plan_reuse(self):
        s, ui = fixture()
        s.oppo_hero.health = 30
        s.my_hand_cards = []
        s.my_last_mana = 0
        s.my_minions = [
            NS(
                entity_id=i,
                card_id="CS2_182",
                zone_pos=i - 9,
                cardtype="MINION",
                attack=4,
                max_health=5,
                num_turns_in_play=3,
                num_attacks_this_turn=0,
                exhausted=False,
            )
            for i in (10, 11, 12)
        ]
        ui["options"] = ui["options"][:1] + [
            {"entity_id": str(i), "type": "ATTACK", "targets": ["2"]}
            for i in (10, 11, 12)
        ]
        diagnostics = []

        def observe(request):
            out = self.engine.request(request)
            diagnostics.append(out["diagnostics"])
            return out

        for n in range(3):
            ui["option_id"] = 30 + n
            if n == 2:
                s.oppo_hero.armor = 3
            result = native_decide(
                NS(request=observe), s, ui, self.pool["Burn Mage #1"], "PRIEST", "abc"
            )
            self.assertEqual(result["actionName"], "minion_attack")
            attacker = result["card"]["entityId"]
            m = next(m for m in s.my_minions if m.entity_id == attacker)
            m.exhausted = True
            m.num_attacks_this_turn = 1
            s.oppo_hero.health -= 4
            ui["options"] = [
                o for o in ui["options"] if str(o["entity_id"]) != str(attacker)
            ]
        self.assertTrue(diagnostics[1]["reused"])
        self.assertTrue(diagnostics[2]["rejected"])
        native_decide(
            NS(request=observe), s, ui, self.pool["Burn Mage #1"], "PRIEST", "different"
        )
        self.assertFalse(diagnostics[-1]["mayContinue"])

    def test_one_session_from_opening_through_opponent(self):
        deck = self.pool["Burn Mage #1"]
        for count in (3, 4):
            with self.subTest(hand=count):
                case = {
                    "deck": deck,
                    "opponentClass": "PRIEST",
                    "mulligan": True,
                    "hand": [None] * count,
                    "openingCheck": True,
                }
                cards = self.engine.request(case)["cards"]
                state, ui = fixture()
                state.game_num_turns_in_play = 0
                state.oppo_hero.health = 30
                state.my_hand_cards = [
                    NS(entity_id=10 + i, card_id=card, zone_pos=i + 1, current_cost=3)
                    for i, card in enumerate(cards)
                ]
                requests = []

                def snapshot(data, requests=requests, state=state, count=count):
                    pending = Mock()
                    pending.request.side_effect = lambda req: (
                        requests.append(req) or self.engine.request(req)
                    )
                    return native_decide(
                        pending, state, data, deck, "PRIEST", "match-" + str(count)
                    )

                snapshot({"phase": "mulligan"})
                reply = self.engine.request(requests[-1])
                session = reply["diagnostics"]["sessionId"]
                self.assertEqual(reply["kind"], "keep")
                state.game_num_turns_in_play = 1
                state.my_total_mana = state.my_last_mana = 1
                state.my_hand_cards = [
                    NS(entity_id=75, card_id="CORE_CS2_029", zone_pos=1, current_cost=4)
                ]
                ui["options"] = ui["options"][:1]
                if count == 4:
                    first = snapshot({"phase": "observe"})
                    self.assertEqual(first["sessionId"], session)
                    state.game_num_turns_in_play = 2
                snapshot(ui)
                first = self.engine.request(requests[-1])["diagnostics"]
                self.assertEqual(first["sessionId"], session)
                self.assertGreaterEqual(first["step"], 2)
                state.game_num_turns_in_play += 1
                other = snapshot({"phase": "observe"})
                self.assertEqual(other["sessionId"], session)
                self.assertEqual(other["step"], first["step"] + 1)
                self.assertEqual(self.engine.request(requests[-1]), other)
                state.game_num_turns_in_play += 1
                state.my_total_mana = state.my_last_mana = 2
                ui["option_id"] += 3
                snapshot(ui)
                final = self.engine.request(requests[-1])["diagnostics"]
                self.assertEqual(final["sessionId"], session)
                self.assertEqual(final["step"], other["step"] + 1)
                self.engine.request({"matchId": "match-" + str(count), "finish": True})
                self.assertNotEqual(
                    self.engine.request(requests[-1])["diagnostics"]["sessionId"],
                    session,
                )

    def test_full_hand_duplicate_cards_keep_entity_order(self):
        state, ui = fixture()
        ui["options"] = ui["options"][:1]
        state.my_hand_cards = [
            NS(
                entity_id=300 + i,
                card_id="CORE_CS2_029",
                zone_pos=i + 1,
                current_cost=4,
            )
            for i in range(10)
        ]
        for step in range(2):

            def check(req, step=step):
                out = self.engine.request(req)
                self.assertEqual(
                    out["diagnostics"]["handIds"],
                    [str(c.entity_id) for c in state.my_hand_cards],
                )
                if step:
                    self.assertTrue(out["diagnostics"]["mayContinue"])
                return out

            native_decide(
                NS(request=check),
                state,
                ui,
                self.pool["Burn Mage #1"],
                "PRIEST",
                "full-hand",
            )
            state.my_hand_cards[0].entity_id = 400
            ui["option_id"] += 1

    def test_opponent_attack_once(self):
        deck = self.pool["Burn Mage #1"]
        state, ui = fixture()
        state.oppo_hero.health = 30
        state.oppo_minions = [
            NS(
                entity_id=88,
                card_id="CS2_182",
                zone_pos=1,
                cardtype="MINION",
                attack=4,
                max_health=5,
                num_turns_in_play=3,
                num_attacks_this_turn=0,
                exhausted=False,
            )
        ]
        ui["options"] = ui["options"][:1]

        def frame(data):
            return native_decide(self.engine, state, data, deck, "PRIEST", "opponent")

        frame(ui)
        state.game_num_turns_in_play = 8
        other = frame({"phase": "observe"})
        state.public_moves = [
            {
                "seq": 50,
                "mine": False,
                "source": "88",
                "target": "1",
                "type": "ATTACK",
                "turn": 8,
                "card": "CS2_182",
            }
        ]
        state.my_hero.health -= 4
        state.oppo_minions[0].exhausted = True
        state.oppo_minions[0].num_attacks_this_turn = 1
        after = frame({"phase": "observe"})
        self.assertEqual(after["sessionId"], other["sessionId"])
        self.assertEqual(after["step"], other["step"] + 1)
        state.oppo_hand_card_num += 1
        self.assertEqual(frame({"phase": "observe"})["step"], after["step"])

    def test_pending_action_is_not_a_receipt(self):
        state, ui = fixture()
        state.my_minions = [
            NS(
                entity_id=77,
                card_id="CS2_182",
                zone_pos=1,
                cardtype="MINION",
                attack=7,
                max_health=5,
                num_turns_in_play=2,
                num_attacks_this_turn=0,
                exhausted=False,
            )
        ]
        state.my_hand_cards = []
        ui["options"][1].update(type="ATTACK", entity_id="77", targets=["2"])
        rows = []

        def request(data):
            result = self.engine.request(data)
            rows.append(result["diagnostics"])
            return result

        def play():
            return native_decide(
                NS(request=request),
                state,
                ui,
                self.pool["Burn Mage #1"],
                "PRIEST",
                "once",
            )

        self.assertEqual(play(), play())
        self.assertEqual(rows[0]["step"], 0)
        ui["option_id"] += 1
        play()
        self.assertFalse(rows[-1]["advanced"])
        self.assertEqual(rows[-1]["step"], 0)
        state.timeline_generation = 1
        play()
        self.assertNotEqual(rows[0]["sessionId"], rows[-1]["sessionId"])
        event = {
            "turn": 7,
            "seq": 51,
            "mine": True,
            "type": "ATTACK",
            "source": "77",
            "target": "2",
            "card": "CS2_182",
        }
        finish = {"matchId": "once", "finish": True, "events": [event]}
        self.assertTrue(self.engine.request(finish)["applied"])
        self.assertFalse(self.engine.request(finish)["applied"])
