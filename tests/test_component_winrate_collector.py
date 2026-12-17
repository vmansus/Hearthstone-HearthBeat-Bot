import base64,json,tempfile,time,unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
from io import StringIO
from src.box_component_collector import main
from src.component_winrate import winrate_path
from src.component_packet_store import PacketPublisher,read_packet

class WinrateCollectorTests(unittest.TestCase):
 def test_actual_receive_branch_publishes_separate_winrate_stream(self):
  payload=dict(myWinRate=7.92,myPlayer=dict(name='Me#123'),oppPlayer=dict(name='Other#456'))
  encoded=base64.b64encode(json.dumps(payload).encode()).decode()
  class Reader:
   def __init__(self,*args,**kwargs):self.finished=False;self.names={'1':'me','2':'other'}
   def snapshot(self,**kwargs):return NS(session_id='client_session:uuid',match_id='match1',turn=4)
  class Script:
   def __init__(self):self.handlers={}
   def on(self,name,fn):self.handlers[name]=fn
   def load(self):
    receive=self.handlers['message']
    receive(dict(type='send',payload=dict(event='ready',hooks=5)),None)
    receive(dict(type='send',payload=dict(event='winrate_packet',encoded=encoded)),None)
  class Session:
   def on(self,*args):pass
   def create_script(self,*args):return Script()
   def detach(self):pass
  with tempfile.TemporaryDirectory() as directory:
   output=Path(directory)/'box-component-10.json'
   PacketPublisher(output.parent/'client-health-10.json').publish(dict(at=time.time(),game_pid=10,local_player_id=1))
   with patch('sys.stdin',StringIO('')),patch('frida.attach',return_value=Session()),patch('src.box_component_collector.resolve_box_process',return_value=(20,Path('HSAng.exe'))),patch('src.game_state.displayed_match.DisplayedMatchReader',Reader),patch('src.box_recovery.BoundBoxRestarter',return_value=Mock()):
    main(20,10,directory,output,duration=.03)
   packet=read_packet(winrate_path(output))
   self.assertEqual(packet['source'],'onUpdateWinrateData');self.assertEqual(packet['display_win_rate'],7)
   self.assertEqual(packet['match_id'],'match1');self.assertTrue(packet['identity_verified'])
   self.assertFalse(output.exists())
