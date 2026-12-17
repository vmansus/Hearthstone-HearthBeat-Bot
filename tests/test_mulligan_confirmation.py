import unittest
from types import SimpleNamespace

from src.flow.mulligan_flow import MulliganFlow, MulliganStatus


class Executor:
    def __init__(self, state, succeeds_on):
        self.state = state
        self.succeeds_on = succeeds_on
        self.confirm_clicks = 0
        self.replacements = []

    def replace_starting_card(self, index, count):
        self.replacements.append((index, count))

    def commit_choose_card(self):
        self.confirm_clicks += 1
        if self.confirm_clicks == self.succeeds_on:
            self.state.mulligan_state = "WAITING"


class MulliganConfirmationTests(unittest.TestCase):
    def test_does_not_click_during_opening_animation(self):
        state=SimpleNamespace(my_hand_cards=[],mulligan_state='INPUT')
        executor=Executor(state,succeeds_on=1)
        executor.mulligan_ui_ready=lambda:False
        def recommendation():
            raise AssertionError('should wait for the UI before reading and selecting')
        flow=MulliganFlow(executor,recommendation,lambda:state)
        result=flow.run()
        self.assertEqual(result.status,MulliganStatus.PENDING)
        self.assertEqual(result.diagnostics,'mulligan_ui_not_ready')
        self.assertEqual(executor.confirm_clicks,0)
        self.assertEqual(executor.replacements,[])

    def test_waiting_does_not_confirm_unreplaced_cards(self):
        state = SimpleNamespace(
            my_hand_cards=[SimpleNamespace(card_id=str(i),entity_id=i) for i in range(3)],
            log_revision=1,is_end=False,game_num_turns_in_play=0,mulligan_state='INPUT')
        action = SimpleNamespace(normalized_instruction='替换1号位卡牌',mulligan_slots=(1,))
        executor = Executor(state,succeeds_on=1)
        flow = MulliganFlow(executor,lambda:action,lambda:state,sleep=lambda _:None)
        result = flow.run()
        self.assertEqual(result.status,MulliganStatus.PENDING)
        state.game_num_turns_in_play=1
        result = flow.verify_pending(state)
        self.assertEqual(result.status,MulliganStatus.CONCEDE)
        self.assertEqual(result.diagnostics,'selected_cards_still_in_hand')

    def test_keep_all_retries_missed_confirmation(self):
        state = SimpleNamespace(
            my_hand_cards=[SimpleNamespace(card_id=str(i), entity_id=i)
                           for i in range(3)],
            log_revision=1, is_end=False, game_num_turns_in_play=0,
            mulligan_state="INPUT")
        action = SimpleNamespace(normalized_instruction="保留全部卡牌",
                                 mulligan_slots=())
        executor = Executor(state, succeeds_on=2)
        flow = MulliganFlow(executor, lambda: action, lambda: state,
                            sleep=lambda _: None)
        result = flow.run()
        self.assertEqual(result.status, MulliganStatus.CONFIRMED)
        self.assertEqual(result.selected_zero_based_slots, ())
        self.assertEqual(executor.confirm_clicks, 2)
        self.assertEqual(executor.replacements, [])

    def test_unconfirmed_click_is_not_reported_as_submitted(self):
        state = SimpleNamespace(
            my_hand_cards=[SimpleNamespace(card_id=str(i), entity_id=i)
                           for i in range(3)],
            log_revision=1, is_end=False, game_num_turns_in_play=0,
            mulligan_state="INPUT")
        action = SimpleNamespace(normalized_instruction="保留全部卡牌",
                                 mulligan_slots=())
        executor = Executor(state, succeeds_on=99)
        flow = MulliganFlow(executor, lambda: action, lambda: state,
                            sleep=lambda _: None)
        result = flow.run()
        self.assertEqual(result.status, MulliganStatus.CONCEDE)
        self.assertEqual(result.diagnostics, "confirmation_not_observed")
        self.assertEqual(executor.confirm_clicks, 4)


if __name__ == "__main__":
    unittest.main()
