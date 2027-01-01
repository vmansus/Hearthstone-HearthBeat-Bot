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
    def test_late_receipt_grace_does_not_reclick_or_mask_stall(self):
        from unittest.mock import patch
        flow,executor,_=self.marked_flow(slots=())
        with patch('src.flow.mulligan_flow.time.monotonic',return_value=100) as clock:
            self.assertEqual(flow.run().status,MulliganStatus.PENDING)
            self.assertTrue(flow.receipt_in_transit())
            clock.return_value=104
            self.assertFalse(flow.receipt_in_transit())
            executor.state.mulligan_state='DONE'
            self.assertEqual(flow.run().status,MulliganStatus.CONFIRMED)
            self.assertEqual(executor.confirm_clicks,4)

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
        self.assertEqual(result.status, MulliganStatus.PENDING)
        self.assertEqual(result.diagnostics, "confirmation_not_observed")
        for _ in range(20):
            self.assertEqual(flow.run().status,MulliganStatus.PENDING)
        self.assertEqual(executor.confirm_clicks, 4)
        state.mulligan_state="WAITING"
        self.assertEqual(flow.run().status,MulliganStatus.CONFIRMED)

    def marked_flow(self,slots=(1,2),count=3):
        state=SimpleNamespace(my_hand_cards=[SimpleNamespace(card_id=str(i),entity_id=i)
            for i in range(1,count+1)],log_revision=1,is_end=False,game_num_turns_in_play=0,mulligan_state='INPUT')
        executor=Executor(state,99)
        flags={str(i):False for i in range(1,min(4,count)+1)}
        executor.info=dict(scene='GAMEPLAY',mulligan_active=True,mulligan_marks=flags)
        executor.mulligan_status=lambda:executor.info
        action=SimpleNamespace(normalized_instruction='stable',mulligan_slots=slots)
        return MulliganFlow(executor,lambda:action,lambda:state,sleep=lambda _:None),executor,flags

    def test_partial_selection_is_not_toggled_again_and_late_receipt_is_observed(self):
        flow,e,flags=self.marked_flow()
        flags['1']=True
        original=e.replace_starting_card
        def click(index,count):
            original(index,count)
            flags[str(index+1)]=True
        e.replace_starting_card=click
        for _ in range(18):
            self.assertEqual(flow.run().diagnostics,'confirmation_not_observed')
        self.assertEqual(e.replacements,[(1,3)])
        self.assertEqual(e.confirm_clicks,4)
        e.state.mulligan_state='DEALING'
        e.state.my_hand_cards=[]
        self.assertEqual(flow.run().status,MulliganStatus.PENDING)
        e.state.my_hand_cards=[SimpleNamespace(entity_id=i) for i in (3,10,11)]
        self.assertEqual(flow.run().status,MulliganStatus.CONFIRMED)

    def test_blocker_and_stale_identity_send_nothing(self):
        flow,e,flags=self.marked_flow()
        e.info['input_block']='stale_season_dialog'
        self.assertEqual(flow.run().diagnostics,'stale_season_dialog')
        del e.info['input_block']
        flags['42']=flags.pop('1')
        self.assertEqual(flow.run().diagnostics,'mulligan_marks_unavailable')
        self.assertEqual((e.replacements,e.confirm_clicks),([],0))

    def test_missing_mark_stops_clicks_and_never_submits_wrong_hand(self):
        flow,e,flags=self.marked_flow()
        for _ in range(18):
            self.assertEqual(flow.run().diagnostics,'mulligan_marks_unconfirmed')
        self.assertEqual(e.replacements,[(0,3)]*3)
        self.assertEqual(e.confirm_clicks,0)

    def test_keep_all_checks_four_entities_without_coin(self):
        flow,e,flags=self.marked_flow((),5)
        flags['4']=True
        self.assertEqual(flow.run().diagnostics,'mulligan_marks_unconfirmed')
        flags['4']=False
        e.succeeds_on=1
        self.assertEqual(flow.run().status,MulliganStatus.CONFIRMED)
        self.assertEqual((e.replacements,e.confirm_clicks),([],1))


if __name__ == "__main__":
    unittest.main()
