import base64
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.box_component_collector import main
from src.component_packet_store import read_packet


class ComponentReconnectTests(unittest.TestCase):
    def test_detached_session_reconnects_and_old_session_events_are_ignored(self):
        sessions=[]
        payload={'data':[{'actionName':'end_turn'}],'turnNum':1}

        class Script:
            def __init__(self,session):self.session=session;self.events={}
            def on(self,name,callback):self.events[name]=callback
            def load(self):
                receive=self.events['message']
                receive({'type':'send','payload':{'event':'ready','hooks':4}},None)
                if len(sessions)==1:
                    self.session.events['detached']('connection-terminated',None)
                else:
                    # A late old-session notification must not tear down the new one.
                    sessions[0].events['detached']('late-notification',None)
                    receive({'type':'send','payload':{'event':'heartbeat','calls':9}},None)
                    receive({'type':'send','payload':{'event':'packet','encoded':
                        base64.b64encode(json.dumps(payload).encode()).decode()}},None)

        class Session:
            def __init__(self):self.events={};sessions.append(self)
            def on(self,name,callback):self.events[name]=callback
            def create_script(self,source):self.script=Script(self);return self.script
            def detach(self):self.events['detached']('application-requested',None)

        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/'packet.json'
            with patch('frida.attach',side_effect=lambda pid:Session()), \
                    patch('src.box_component_collector.resolve_box_process',return_value=(1,Path('box.exe'))), \
                    patch('src.box_recovery.BoundBoxRestarter'), \
                    patch('src.game_state.displayed_match.DisplayedMatchReader.snapshot',
                          return_value=SimpleNamespace(match_id='current')), \
                    redirect_stdout(StringIO()):
                main(1,2,directory,target,duration=1.1)
            self.assertEqual(len(sessions),2)
            self.assertEqual(read_packet(target)['payload'],payload)
            health=read_packet(target.with_suffix('.health.json'))
            self.assertTrue(health['connected'])
            self.assertEqual(health['callbacks'],9)


if __name__=='__main__':unittest.main()
