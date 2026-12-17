import json
from pathlib import Path
import tempfile
import unittest

from src.special_validation_plan import select_validation_deck
from src.component_packet_store import read_packet


class ValidationPlanTests(unittest.TestCase):
    def test_natural_boundary_advances_only_confirmed_actions_then_restores(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);path=root/'plan.json'
            path.write_text(json.dumps(dict(state='active',game_pid=10,worker_pid=None,started_at=100,
                restore_deck='Original',stages=[dict(deck='Forge',required=['forge']),dict(deck='Titan',required=['titan_power'])])),encoding='utf8')
            self.assertEqual(select_validation_deck(path,'Original',20,10),'Forge')
            events=root/'special-action-events.jsonl'
            events.write_text(json.dumps(dict(at=101,event='input_submitted',action='forge'))+'\n',encoding='utf8')
            self.assertEqual(select_validation_deck(path,'Forge',20,10),'Forge')
            with events.open('a',encoding='utf8') as stream:stream.write(json.dumps(dict(at=102,event='confirmed',action='forge'))+'\n')
            self.assertEqual(select_validation_deck(path,'Forge',20,10),'Titan')
            with events.open('a',encoding='utf8') as stream:stream.write(json.dumps(dict(at=103,event='confirmed',action='titan_power'))+'\n')
            self.assertEqual(select_validation_deck(path,'Titan',20,10),'Original')
            self.assertEqual(read_packet(path)['state'],'completed')

    def test_other_client_or_new_worker_cannot_inherit_test_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'plan.json';path.write_text(json.dumps(dict(state='active',game_pid=10,worker_pid=20)),encoding='utf8')
            self.assertEqual(select_validation_deck(path,'Original',21,10),'Original')
            self.assertEqual(select_validation_deck(path,'Original',20,11),'Original')


    def test_queue_query_disconnect_blocks_matching_and_rebuilds_reader(self):
        import os
        from unittest.mock import Mock,patch
        from src.special_validation_plan import ensure_validation_queue
        import src.special_validation_plan as plan
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'plan.json'
            path.write_text(json.dumps(dict(game_pid=10,worker_pid=os.getpid(),casual_required=True)),encoding='utf8')
            reader=Mock(pid=10,operation='ensure_casual');reader.execute.side_effect=RuntimeError('RPC disconnected')
            with patch.dict(os.environ,{'HS_BOX_GAME_PID':'10'}),patch.object(plan,'_session_tools',reader):
                self.assertFalse(ensure_validation_queue(path))
                self.assertIsNone(plan._session_tools)
                reader.close.assert_called_once()
