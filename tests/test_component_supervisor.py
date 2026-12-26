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
        clock=[0]
        with tempfile.TemporaryDirectory() as directory:
            supervisor=CollectorSupervisor(['owned-collector'],Path(directory)/'log.txt',
                                           notify=Mock(),spawn=spawn,clock=lambda:clock[0])
            supervisor.tick();supervisor.tick()
            self.assertEqual(spawn.call_count,1)
            clock[0]=1
            supervisor.tick()
            self.assertEqual(spawn.call_count,2)
            supervisor.close();supervisor.tick()
            second.terminate.assert_called_once()
            first.terminate.assert_not_called()
            self.assertEqual(spawn.call_count,2)

    def test_repeated_crashes_have_a_restart_budget(self):
        clock=[0];dead=Mock(returncode=1);dead.poll.return_value=1
        spawn=Mock(return_value=dead)
        with tempfile.TemporaryDirectory() as directory:
            supervisor=CollectorSupervisor(['owned'],Path(directory)/'log.txt',
                notify=Mock(),spawn=spawn,clock=lambda:clock[0])
            for _ in range(20):
                supervisor.tick();clock[0]+=60
            self.assertEqual(spawn.call_count,6)
            self.assertTrue(supervisor.retry.blocked)

    def test_disk_full_on_spawn_pauses_without_repeated_launches(self):
        import errno
        spawn=Mock(side_effect=OSError(errno.ENOSPC,'full'));notice=Mock()
        with tempfile.TemporaryDirectory() as directory:
            supervisor=CollectorSupervisor(['owned'],Path(directory)/'log.txt',
                notify=notice,spawn=spawn)
            for _ in range(20):supervisor.tick()
            spawn.assert_called_once();notice.assert_called_once()
            self.assertIn('磁盘空间不足',notice.call_args.args[0])


if __name__=='__main__':unittest.main()
