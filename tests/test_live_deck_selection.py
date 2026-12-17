import copy
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from src.deck_selection import LiveDeckSelector, DeckSelectionPending, select_bound_deck


class LiveDeckSelectionTests(unittest.TestCase):
    def setUp(self):
        self.ui = dict(ready=True, scene='TOURNAMENT', width=1000, height=600,
            page_count=3, current_page=0, selected_id='old',
            next=dict(x=700, y=300, z=20), previous=dict(x=100, y=300, z=20),
            decks=[dict(name='New deck', deck_id='7', page=1, slot=3, active=True,
                        selectable=True, point=dict(x=400,y=300,z=20)),
                   dict(name='New deck', deck_id='8', page=0, slot=0, active=True,
                        selectable=True, point=dict(x=200,y=300,z=20))])
        self.reader=Mock();self.reader.execute.side_effect=lambda:copy.deepcopy(self.ui)
        self.click=Mock();self.click.hearthstone_action_session.side_effect=lambda *_:nullcontext()
        self.selector=LiveDeckSelector(self.reader,self.click,
            lambda:SimpleNamespace(size=(1000,600)),sleep=lambda _:None)

    def test_actual_order_first_duplicate_and_selection_id_ack(self):
        def press(x,y):
            if x==700:self.ui['current_page']=1
            elif x==400:self.ui['selected_id']='7'
            else:self.fail('wrong deck clicked')
        self.click.click_client_point.side_effect=press
        result=self.selector.select('New deck')
        self.assertEqual((result.deck_id,result.page,result.slot),('7',1,3))
        self.assertEqual(self.click.click_client_point.call_count,2)

    def test_no_click_when_resize_or_hidden_or_missing(self):
        self.ui['current_page']=1
        for field,value in [('width',1200),('decks',[]),('scene','GAMEPLAY')]:
            with self.subTest(field=field):
                before=copy.deepcopy(self.ui);self.ui[field]=value
                with self.assertRaises(DeckSelectionPending):self.selector.select('New deck')
                self.click.click_client_point.assert_not_called();self.ui=before

    def test_rpc_success_without_selected_id_is_not_success(self):
        self.ui['current_page']=1
        with self.assertRaisesRegex(DeckSelectionPending,'确认'):self.selector.select('New deck')
        self.assertEqual(self.click.click_client_point.call_count,1)

    def test_already_selected_does_not_click(self):
        self.ui['selected_id']='7'
        self.assertEqual(self.selector.select('New deck').deck_id,'7')
        self.click.click_client_point.assert_not_called()

    def test_bound_client_is_used_even_without_component_environment(self):
        client=SimpleNamespace(pid=44, executable='C:/Games/Hearthstone.exe', is_alive=lambda:True)
        with patch('get_screen.get_bound_client',return_value=client), \
             patch('src.deck_selection._live_selector',None), \
             patch('src.deck_selection.LiveDeckSelector') as factory:
            select_bound_deck('New deck',None,None)
        self.assertEqual(factory.call_args.args[0].pid,44)
        factory.return_value.select.assert_called_once_with('New deck',None)

    def test_stale_client_binding_cannot_select_or_queue(self):
        client=SimpleNamespace(pid=44, is_alive=lambda:False)
        with patch('get_screen.get_bound_client',return_value=client), \
             patch('src.deck_selection.LiveDeckSelector') as factory:
            with self.assertRaises(DeckSelectionPending):select_bound_deck('New deck',None,None)
        factory.assert_not_called()


class LiveQueueTests(unittest.TestCase):
    def run_queue(self,value):
        from src.deck_selection import match_bound_queue
        client=SimpleNamespace(pid=44,executable='game',is_alive=lambda:True)
        self.selector=Mock();self.selector._snapshot.return_value=value
        with patch('get_screen.get_bound_client',return_value=client), \
             patch('src.client_session_tools.ClientSessionTools') as factory, \
             patch('src.deck_selection.LiveDeckSelector',return_value=self.selector):
            factory.return_value.execute.return_value=dict(handled=True)
            try:return match_bound_queue()
            finally:
                self.factory_calls=factory.call_args_list
                self.assertGreaterEqual(factory.return_value.close.call_count,1)

    def test_queue_uses_guarded_native_callback_with_expected_deck(self):
        value=dict(selected_id='7',ranked=False,visuals='VFT_CASUAL',play=dict(enabled=True,point=dict(x=927,y=558,z=178)))
        self.assertTrue(self.run_queue(value))
        self.selector._press.assert_not_called()
        self.assertEqual(self.factory_calls[-1].kwargs,dict(operation='start_casual',argument='7'))

    def test_ranked_or_disabled_play_cannot_queue(self):
        for ranked,visuals,enabled in [(True,'VFT_CASUAL',True),(False,'VFT_WILD',True),(False,'VFT_CASUAL',False)]:
            with self.subTest(ranked=ranked,visuals=visuals,enabled=enabled):
                with self.assertRaises(DeckSelectionPending):
                    self.run_queue(dict(selected_id='7',ranked=ranked,visuals=visuals,play=dict(enabled=enabled)))
                self.selector._press.assert_not_called()
