from contextlib import redirect_stdout
import errno
from io import StringIO
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from unittest.mock import Mock

from src.collector_connection import ConnectionRecovery, connection_notice
from src.component_packet_store import read_packet


class PermissionDeniedError(Exception):
    pass


def conflict(cache):
    return PermissionDeniedError('error moving file ' + str(cache / 'frida-helper-x86_64.exe.0123456789ab')
                                 + ': Permission denied')


class CollectorConnectionTests(unittest.TestCase):
    def test_conflicting_cache_is_preserved_and_budget_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            cache=Path(directory)/'frida-17.30.1-0123456789abcdef'
            cache.mkdir();(cache/'frida-helper-x86_64.exe').write_bytes(b'original')
            recovery=ConnectionRecovery([directory])
            status=recovery.failure(conflict(cache),10)
            backup=Path(status['preserved_cache'])
            self.assertEqual((backup/'frida-helper-x86_64.exe').read_bytes(),b'original')
            self.assertFalse(cache.exists())
            self.assertFalse(recovery.ready(10.9));self.assertTrue(recovery.ready(11))
            cache.mkdir();(cache/'partial').write_bytes(b'new')
            restarted=ConnectionRecovery([directory])
            status=restarted.failure(conflict(cache),12)
            self.assertEqual(status['state'],'blocked')
            self.assertFalse(restarted.ready(100000))
            self.assertEqual((cache/'partial').read_bytes(),b'new')
            self.assertEqual(len(list(Path(directory).iterdir())),2)

    def test_unrelated_permission_path_and_non_helper_error_are_never_moved(self):
        with tempfile.TemporaryDirectory() as directory,tempfile.TemporaryDirectory() as outside:
            cache=Path(outside)/'frida-17.30.1-0123456789abcdef';cache.mkdir()
            recovery=ConnectionRecovery([directory])
            self.assertEqual(recovery.failure(conflict(cache),0)['code'],'connection_failed')
            self.assertTrue(cache.exists())
            inside=Path(directory)/cache.name;inside.mkdir()
            recovery.failure(RuntimeError(str(conflict(inside))),1)
            self.assertTrue(inside.exists())
            ordinary=Path(directory)/'personal';ordinary.mkdir()
            recovery.failure(conflict(ordinary),2)
            self.assertTrue(ordinary.exists())

    def test_equivalent_temporary_root_alias_is_canonicalized_before_recovery(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'alias').mkdir()
            cache=root/'frida-17.30.1-0123456789abcdef';cache.mkdir()
            alias=root/'alias'/'..'/cache.name
            recovery=ConnectionRecovery([root.resolve()])
            status=recovery.failure(conflict(alias),0)
            self.assertEqual(status['code'],'helper_cache_conflict')
            self.assertEqual(status['state'],'backoff')
            self.assertTrue(Path(status['preserved_cache']).is_dir())
            self.assertFalse(cache.exists())

    def test_failed_quarantine_blocks_without_repeated_renames(self):
        with tempfile.TemporaryDirectory() as directory:
            cache=Path(directory)/'frida-17.30.1-0123456789abcdef';cache.mkdir()
            recovery=ConnectionRecovery([directory])
            with patch.object(Path,'rename',side_effect=PermissionError('locked')) as rename:
                status=recovery.failure(conflict(cache),0)
                self.assertTrue(recovery.blocked);self.assertFalse(recovery.ready(9999))
                rename.assert_called_once()
            self.assertIn('无法移开缓存',connection_notice(status))

    def test_retry_deadlines_are_bounded_and_heartbeat_resets_budget(self):
        recovery=ConnectionRecovery([])
        for attempt,delay in enumerate((1,2,4,8,16),1):
            now=attempt*100
            status=recovery.failure(RuntimeError('unavailable'),now)
            self.assertEqual(status['retry_seconds'],delay)
            self.assertFalse(recovery.ready(now+delay-.01));self.assertTrue(recovery.ready(now+delay))
        status=recovery.failure(RuntimeError('unavailable'),600)
        self.assertEqual(status['state'],'blocked');self.assertFalse(recovery.ready(99999))
        recovery.connected()
        self.assertEqual(recovery.attempts,0);self.assertTrue(recovery.ready(600))

    def test_disk_full_is_explicit_and_does_not_keep_writing(self):
        recovery=ConnectionRecovery([])
        status=recovery.failure(OSError(errno.ENOSPC,'full'),0)
        self.assertEqual(status['code'],'disk_full');self.assertFalse(recovery.ready(9999))
        self.assertIn('磁盘空间不足',connection_notice(status))
        wrapped=ConnectionRecovery([]).failure(PermissionDeniedError('No space left on device'),0)
        self.assertEqual(wrapped['state'],'blocked');self.assertEqual(wrapped['code'],'disk_full')

    def test_failed_path_inspection_does_not_restart_collector(self):
        recovery=ConnectionRecovery([])
        with patch.object(recovery,'_cache',side_effect=PermissionError('inspection denied')):
            status=recovery.failure(PermissionDeniedError('denied'),0)
        self.assertEqual(status['state'],'backoff')
        self.assertEqual(recovery.attempts,1)

    def test_collector_keeps_health_alive_while_backing_off(self):
        from src.box_component_collector import main
        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/'packet.json'
            with patch('sys.stdin',StringIO('')),patch('frida.attach',side_effect=RuntimeError('unavailable')) as attach, \
                 patch('src.box_component_collector.resolve_box_process',return_value=(1,Path('box.exe'))), \
                 patch('src.box_recovery.BoundBoxRestarter') as restarter, \
                 patch('src.game_state.displayed_match.DisplayedMatchReader.snapshot',return_value=SimpleNamespace(match_id='m')), \
                 redirect_stdout(StringIO()):
                main(1,2,directory,target,duration=.25)
            self.assertEqual(attach.call_count,1)
            health=read_packet(target.with_suffix('.health.json'))
            self.assertFalse(health['connected'])
            self.assertEqual(health['connection']['state'],'backoff')
            self.assertEqual(health['connection']['attempts'],1)
            restarter.return_value.restart.assert_not_called()

    def test_blocked_health_is_visible_once_and_not_reported_as_reconnecting(self):
        from src.box_component_data import BoxComponentCapture,BoxDataUnavailable
        import time
        capture=object.__new__(BoxComponentCapture)
        capture.path=Path('packet.json');capture.game_pid=2
        capture.matches=SimpleNamespace(snapshot=lambda:SimpleNamespace(phase='player_turn',match_id='m'))
        health=dict(game_pid=2,updated_at=time.time(),connected=False,
                    connection=dict(state='blocked',code='helper_cache_conflict',attempts=1,message='缓存冲突'))
        output=StringIO()
        with patch('src.component_packet_store.read_packet',return_value=health),redirect_stdout(output):
            for _ in range(3):
                with self.assertRaisesRegex(BoxDataUnavailable,'component_transport_blocked'):
                    capture._capture()
        self.assertEqual(output.getvalue().count('自动重连已暂停'),1)

    def test_script_load_failure_detaches_session_and_ignores_late_ready(self):
        from src.box_component_collector import main
        script=Mock();script.create_script=None
        callbacks={}
        script.on.side_effect=lambda event,callback: callbacks.update({event:callback})
        script.load.side_effect=RuntimeError('load failed')
        session=Mock();session.create_script.return_value=script
        session.detach.side_effect=lambda: callbacks['message'](
            dict(type='send',payload=dict(event='ready',hooks=5)),None)
        with tempfile.TemporaryDirectory() as directory:
            target=Path(directory)/'packet.json'
            with patch('sys.stdin',StringIO('')),patch('frida.attach',return_value=session), \
                 patch('src.box_component_collector.resolve_box_process',return_value=(1,Path('box.exe'))), \
                 patch('src.box_recovery.BoundBoxRestarter'), \
                 patch('src.game_state.displayed_match.DisplayedMatchReader.snapshot',return_value=SimpleNamespace(match_id='m')), \
                 redirect_stdout(StringIO()):
                main(1,2,directory,target,duration=.15)
            session.detach.assert_called_once()
            self.assertFalse(read_packet(target.with_suffix('.health.json'))['connected'])


if __name__=='__main__': unittest.main()
