import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

from src.box_component_data import BoxDataUnavailable
from src.live_policy import LiveCapture
from src.native_decision import native_decide
from tests import test_cthun_targeted_choice as fixture


class LocalTargetTests(unittest.TestCase):
    def setUp(self):
        t = self.t = fixture.CthunTargetedChoiceTests()
        t.setUp()
        t.enemy.update(entity_id="53", card_id="CORE_DRG_107", position=1)
        t.ui["choice"].update(id=4, source=35, entity_ids=["53"])
        t.state.game_step = "MAIN_START_TRIGGERS"
        t.state.game_num_turns_in_play = 6
        t.state.my_minions = t.state.my_hand_cards = []
        t.state.my_locations = t.state.oppo_locations = []
        t.state.my_hero_power = t.state.oppo_hero_power = None
        t.state.oppo_minions = [NS(**t.enemy, zone_pos=1, cardtype="MINION")]
        t.state.my_total_mana = t.state.my_last_mana = 2
        t.state.oppo_hand_card_num = 4
        matches = Mock(step=t.state.game_step)
        matches.snapshot.return_value = NS(
            match_id="test", phase="waiting", turn=6, option_id=None
        )
        engine = self.engine = Mock()
        engine.request.return_value = {"kind": "choice", "selected": ["53"]}

        class Local:
            def decide_frame(self, state, ui, match):
                return native_decide(engine, state, ui, "deck", "MAGE", match)

        self.cap = LiveCapture(
            Local(), t.r, lambda: t.state, lambda: None, matches, Path(".")
        )

    def test_gaze_without_popup_uses_live_entity_and_waits_for_receipt(self):
        t = self.t
        frame = self.cap.capture()
        self.assertEqual(frame.payload["choiceId"], 4)
        self.assertEqual(frame.payload["data"][0]["card"]["entityId"], "53")
        t.c.ui_reader = t.r
        t.flow.start(frame, t.state)
        t.c.click_live_entity.assert_called_once_with("53")
        self.assertIsNotNone(t.flow.pending)
        t.ui.update(answered_choice_ids=[4], pending_choice_target=False)
        t.flow.advance(t.state)
        self.assertEqual(t.flow.events[-1]["proof"], "server_entities_chosen_confirmed")

    def test_excluded_or_inactive_target_never_becomes_a_choice(self):
        for values in (
            {"target_legal": False},
            {"target_legal": True, "active": False},
        ):
            self.t.enemy.update(values)
            with self.assertRaises(BoxDataUnavailable):
                self.cap.capture()
        self.engine.request.assert_not_called()

    def test_changed_target_before_click_invalidates_frame(self):
        self.engine.request.side_effect = lambda _: (
            self.t.enemy.update(target_legal=False)
            or {"kind": "choice", "selected": ["53"]}
        )
        with self.assertRaises(BoxDataUnavailable):
            self.cap.capture()
        self.t.c.message_input.click.assert_not_called()

    def test_same_card_on_two_enemies_preserves_model_entity(self):
        t = self.t
        t.ui["enemy_board"].insert(0, dict(t.enemy, entity_id="52", position=2))
        t.ui["choice"]["entity_ids"].append("52")
        t.state.oppo_minions.append(
            NS(entity_id="52", card_id="CORE_DRG_107", zone_pos=2, cardtype="MINION")
        )
        t.c.ui_reader = t.r
        t.flow.start(self.cap.capture(), t.state)
        t.c.click_live_entity.assert_called_once_with("53")
