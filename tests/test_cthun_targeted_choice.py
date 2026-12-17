import copy,json,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock
from contextlib import nullcontext
from src.special_action_flow import SpecialActionFlow
from src.window_geometry import WindowGeometry

class CthunTargetedChoiceTests(unittest.TestCase):
 def setUp(self):
  self.packets=json.loads((Path(__file__).parent/'fixtures/cthun-targeted-choice.json').read_text(encoding='utf8'))
  self.enemy=dict(entity_id='enemy',card_id='BE_204',position=3,zone='PLAY',card_type='MINION',active=True,target_legal=True,point=dict(x=700,y=200,z=20))
  self.ui=dict(width=1000,height=600,game_ready=True,is_my_turn=True,option_id=None,hand=[],board=[],enemy_board=[self.enemy],hero=None,power=None,enemy_hero=None,
   pending_choice_target=True,target_mode=False,held_card=None,answered_choice_ids=[],choice=dict(shown=False,suboption=False,id=12,source=99,entity_ids=['enemy'],cards=[],selected=[],count_min=1,count_max=1))
  self.r=Mock();self.r.snapshot.side_effect=lambda _:copy.deepcopy(self.ui)
  self.c=Mock();self.c.hearthstone_action_session.side_effect=lambda _:nullcontext()
  self.flow=SpecialActionFlow(self.r,self.c,lambda:WindowGeometry(5,(0,0,1000,600),120))
  self.state=NS(is_my_turn=True,is_end=False,game_generation=1,game_num_turns_in_play=7)
 def test_recorded_cthun_gaze_target_choice_clicks_enemy_without_a_popup(self):
  self.flow.start(NS(payload=self.packets[2]),self.state)
  self.c.message_input.click.assert_called_once_with(5,(700,200),'left')
  self.assertIsNotNone(self.flow.pending)
  self.ui['answered_choice_ids']=[12];self.ui['pending_choice_target']=False
  self.flow.advance(self.state)
  self.assertIsNone(self.flow.pending)
  self.assertEqual(self.flow.events[-1]['proof'],'server_entities_chosen_confirmed')
 def test_new_prompt_can_acknowledge_the_target_choice_before_options_return(self):
  self.flow.start(NS(payload=self.packets[2]),self.state)
  self.ui['pending_choice_target']=False;self.ui['choice'].update(id=13,shown=True,cards=[dict(entity_id='rage',card_id='BE_013t1',position=1,active=True,point=dict(x=300,y=250,z=20))])
  self.flow.advance(self.state);self.assertIsNone(self.flow.pending)
  self.flow.start(NS(payload=self.packets[3]),self.state)
  self.c.message_input.click.assert_called_with(5,(300,250),'left')
 def test_stale_choice_id_never_points_at_a_new_prompt(self):
  self.ui['choice']['id']=13
  self.assertEqual(self.flow.start(NS(payload=self.packets[2]),self.state),'waiting_box_option')
  self.c.message_input.click.assert_not_called()
 def test_same_card_and_position_on_friendly_side_cannot_steal_enemy_target(self):
  friend=copy.deepcopy(self.enemy);friend['entity_id']='friendly';friend['point']['x']=200;self.ui['board']=[friend]
  self.ui['choice']['entity_ids']=['enemy','friendly']
  self.flow.start(NS(payload=self.packets[2]),self.state)
  self.c.message_input.click.assert_called_once_with(5,(700,200),'left')
 def test_no_interactive_target_does_not_invent_a_point(self):
  self.ui['choice']['entity_ids']=[];self.enemy['target_legal']=False
  self.flow.start(NS(payload=self.packets[2]),self.state)
  self.c.message_input.click.assert_not_called()
