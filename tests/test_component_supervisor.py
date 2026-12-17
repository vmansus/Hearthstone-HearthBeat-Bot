from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from src.box_component_supervisor import CollectorSupervisor


class ComponentSupervisorTests(unittest.TestCase):
    def test_recovers_dead_collector_and_never_restarts_after_stop(self):
        first=Mock(returncode=1);first.poll.return_value=1
        second=Mock();second.poll.return_value=None
        spawn=Mock(side_effect=[first,second])
        with tempfile.TemporaryDirectory() as directory:
            supervisor=CollectorSupervisor(['owned-collector'],Path(directory)/'log.txt',
                                           notify=Mock(),spawn=spawn)
            supervisor.tick();supervisor.tick();supervisor.tick()
            self.assertEqual(spawn.call_count,2)
            supervisor.close();supervisor.tick()
            second.terminate.assert_called_once()
            first.terminate.assert_not_called()
            self.assertEqual(spawn.call_count,2)


if __name__=='__main__':unittest.main()
