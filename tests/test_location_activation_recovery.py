import copy, unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock
from contextlib import nullcontext
from src.special_action_flow import SpecialActionFlow
from src.window_geometry import WindowGeometry


class LocationActivationRecoveryTests(unittest.TestCase):
 def setUp(self):
  self.now=0
  self.source=dict(entity_id='loc',card_id='REV_362',card_type='LOCATION',zone='PLAY',position=1,exhausted=0,active=True,point=dict(x=150,y=300,z=1))
  self.target=dict(entity_id='target',card_id='ALLY',card_type='MINION',zone='PLAY',position=2,active=True,point=dict(x=250,y=300,z=1))
  self.ui=dict(width=1000,height=600,game_ready=True,is_my_turn=True,input_enabled=True,game_busy=False,option_id=10,
   board=[self.source,self.target],hand=[],enemy_board=[],choice=dict(shown=False),selected_source=None,target_mode=False,
   options=[dict(entity_id='loc',error='NONE',targets=['target'])])
  self.click=Mock();self.click.hearthstone_action_session.side_effect=lambda *_:nullcontext()
  self.reader=Mock();self.reader.snapshot.side_effect=lambda _:copy.deepcopy(self.ui)
  self.flow=SpecialActionFlow(self.reader,self.click,lambda:WindowGeometry(5,(0,0,1000,600),120),clock=lambda:self.now)
  self.state=NS(is_my_turn=True,is_end=False,game_generation=1,timeline_generation=0,game_num_turns_in_play=3)
 def start(self,target=False):
  action=dict(actionName='location_power',card=dict(cardId=self.source['card_id'],ZONE_POSITION=1))
  if target:action['target']=dict(cardId='ALLY',position=2)
  frame=NS(frame_id='1',payload=dict(status=2,optionId=10,choiceId=-1,data=[action]))
  self.assertTrue(self.flow.handles(frame));self.flow.start(frame,self.state)
 def advance(self):return self.flow.advance(self.state)
 def test_no_target_location_uses_server_confirmation_and_one_retry(self):
  self.source['card_id']='BE_251';self.start()
  self.now=.9;self.advance();self.assertEqual(self.click.message_input.click.call_count,1)
  self.now=1;self.advance();self.assertEqual(self.click.message_input.click.call_count,2)
  self.now=2;self.advance();self.assertEqual(self.click.message_input.click.call_count,2)
  self.ui['option_id']=11;self.source['exhausted']=1;self.advance()
  self.assertIsNone(self.flow.pending);self.assertEqual(self.flow.events[-1]['event'],'confirmed')
 def test_targeted_location_retries_source_then_clicks_target_once(self):
  self.start(target=True);self.now=1;self.advance()
  self.ui.update(target_mode=True,selected_source='loc');self.target['target_legal']=True
  self.advance();self.advance()
  self.assertEqual(self.click.message_input.click.call_count,3)
  self.ui.update(target_mode=False,option_id=11);self.advance();self.assertIsNone(self.flow.pending)
 def test_cooldown_illegal_replaced_selection_and_animation_prevent_retry(self):
  changes=[lambda:self.source.update(exhausted=1),lambda:self.ui['options'][0].update(error='REQ_NOT_EXHAUSTED_LOCATION'),
   lambda:self.source.update(entity_id='other'),lambda:self.ui.update(selected_source='different'),
   lambda:self.ui.update(input_enabled=False),lambda:self.ui.update(game_busy=True)]
  for change in changes:
   with self.subTest(change=change):
    self.setUp();self.start(target=True);change();self.now=2;self.advance()
    self.assertEqual(self.click.message_input.click.call_count,1)
