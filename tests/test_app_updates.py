import hashlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from src.app_updates import (REPOSITORY, UpdateService, select_release,
    validate_staged, version_key, allowed_url, wait_for_handoff, atomic_json, handoff_payload)


def release(version='0.3.0-rc9', content=b'valid-update'):
    commit='a'*40
    name='HearthBeat-Bot-'+version+'.exe'
    manifest=dict(schema=1,repository=REPOSITORY,version=version,commit=commit,run_id='123',
        files={name:hashlib.sha256(content).hexdigest()})
    raw=json.dumps(manifest).encode()
    def asset(filename,data):
        return dict(name=filename,size=len(data),state='uploaded',digest='sha256:'+hashlib.sha256(data).hexdigest(),
            browser_download_url='https://github.com/'+REPOSITORY+'/releases/download/v'+version+'/'+filename)
    return dict(draft=False,prerelease='-' in version,tag_name='v'+version,target_commitish=commit,
        assets=[asset(name,content),asset('release-manifest.json',raw)]),raw


class AppUpdateTests(unittest.TestCase):
    def test_versions_use_numeric_rc_order_and_never_downgrade(self):
        self.assertGreater(version_key('0.3.0-rc10'),version_key('0.3.0-rc9'))
        self.assertGreater(version_key('0.3.0'),version_key('0.3.0-rc10'))
        item,_=release()
        self.assertIsNone(select_release([item],'0.3.0-rc9',True))
        self.assertIsNone(select_release([item],'0.3.0-rc8',False))

    def test_draft_foreign_assets_or_unbound_commit_are_rejected(self):
        for mutate in (lambda r:r.update(draft=True),lambda r:r.update(target_commitish='main'),
                lambda r:r['assets'][0].update(browser_download_url='https://example.org/update.exe'),
                lambda r:r['assets'][0].update(name='../update.exe')):
            item,_=release();mutate(item)
            self.assertIsNone(select_release([item],'0.3.0-rc8',True))

    def service(self, folder, content=b'valid-update', supplied=None):
        item,raw=release(content=content)
        selected=select_release([item],'0.3.0-rc8',True)
        transport=Mock()
        def request(url):
            return io.BytesIO(raw if url.endswith('release-manifest.json') else (content if supplied is None else supplied))
        transport.open.side_effect=request
        return UpdateService(folder,'0.3.0-rc8',transport),selected

    def test_download_is_hash_verified_before_atomic_install(self):
        with tempfile.TemporaryDirectory() as folder:
            service,item=self.service(folder)
            path=service.download(item)
            self.assertEqual(path.read_bytes(),b'valid-update')
            self.assertFalse(list(path.parent.glob('*.part')))
            service.transport.open.reset_mock()
            self.assertEqual(service.download(item),path)
            self.assertEqual(service.transport.open.call_count,1) # manifest still verified

    def test_corrupt_or_truncated_download_never_becomes_executable(self):
        for supplied in (b'bad',b'x'*100):
            with tempfile.TemporaryDirectory() as folder:
                service,item=self.service(folder,supplied=supplied)
                with self.assertRaises(ValueError):service.download(item)
                self.assertFalse(list(Path(folder).rglob('*.exe')))
                self.assertFalse(list(Path(folder).rglob('*.part')))

    def test_manifest_commit_mismatch_cannot_start_preparation(self):
        with tempfile.TemporaryDirectory() as folder:
            service,item=self.service(folder)
            item.__dict__['commit']='b'*40
            with patch('src.app_updates.subprocess.run') as execute:
                with self.assertRaises(ValueError):service.prepare(item)
                execute.assert_not_called()

    def test_redirects_cannot_leave_https_github_hosts(self):
        for url in ('http://github.com/update','https://github.com.evil.invalid/update',
                    'https://user:password@github.com/update','https://github.com:444/update'):
            self.assertFalse(allowed_url(url))
        self.assertTrue(allowed_url('https://release-assets.githubusercontent.com/asset'))

    def test_anonymous_api_limit_uses_official_feed_and_bounded_manifest(self):
        from urllib.error import HTTPError
        item,raw=release();manifest=json.loads(raw)
        manifest['sizes']={item['assets'][0]['name']:item['assets'][0]['size']}
        feed=('<feed xmlns="http://www.w3.org/2005/Atom"><entry><link href="https://github.com/'
              +REPOSITORY+'/releases/tag/v0.3.0-rc9" /></entry></feed>').encode()
        transport=Mock();transport.json.side_effect=HTTPError('api',403,'rate limit',{},None)
        transport.open.side_effect=lambda url:io.BytesIO(feed if url.endswith('.atom') else json.dumps(manifest).encode())
        with tempfile.TemporaryDirectory() as folder:
            service=UpdateService(folder,'0.3.0-rc8',transport)
            selected=service.check(True)
            self.assertEqual(selected.version,'0.3.0-rc9')
            self.assertEqual(service.last_source,'release_feed')
            self.assertIsNone(service.check(False))

    def test_feed_never_accepts_xml_entities_or_external_asset_sizes(self):
        transport=Mock();transport.open.return_value=io.BytesIO(b'<!DOCTYPE feed [<!ENTITY x "bad">]><feed/>')
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):UpdateService(folder,'0.3.0-rc8',transport).check_feed(True)

    def staged(self,folder):
        service,item=self.service(folder)
        exe=service.download(item)
        application=Path(folder)/'packages/test/EmberArk';application.mkdir(parents=True)
        (application/'EmberArk.exe').write_bytes(b'gui')
        return dict(version=item.version,application=str(application),launcher=str(exe),digest=item.exe['digest'][7:])

    def test_tampering_after_download_is_detected_before_handoff(self):
        with tempfile.TemporaryDirectory() as folder:
            staged=self.staged(folder);validate_staged(folder,staged)
            Path(staged['launcher']).write_bytes(b'changed')
            with self.assertRaises(ValueError):validate_staged(folder,staged)

    def test_handoff_is_version_path_token_and_old_pid_identity_bound(self):
        with tempfile.TemporaryDirectory() as folder:
            staged=self.staged(folder)
            packet=handoff_payload(staged,123,10.,'old',True,5,'game',None)
            atomic_json(Path(folder)/'updates/handoff.json',packet)
            with patch('psutil.Process',return_value=NS(create_time=lambda:11.)):
                result=wait_for_handoff(folder,packet['token'],staged['application'],staged['version'])
            self.assertEqual(result['game_pid'],5) # reused PID is not waited on or killed
            with self.assertRaises(ValueError):wait_for_handoff(folder,'0'*32,staged['application'],staged['version'])

    def test_preparation_requires_isolated_gui_probe_before_staging(self):
        with tempfile.TemporaryDirectory() as folder:
            service,item=self.service(folder)
            application=Path(folder)/'packages/new/EmberArk';application.mkdir(parents=True)
            (application/'EmberArk.exe').write_bytes(b'gui')
            def bootstrap(args,**kwargs):
                Path(args[2]).write_text(json.dumps(dict(verified=True,version=item.version,
                    application=str(application),data=str(Path(folder).resolve()))),encoding='utf8')
            with patch('src.app_updates.subprocess.run',side_effect=bootstrap), \
                    patch('src.app_updates.verify_prepared_gui',side_effect=RuntimeError('bad GUI')):
                with self.assertRaises(RuntimeError):service.prepare(item)
            self.assertFalse((Path(folder)/'updates/staged.json').exists())


class DesktopUpdateBoundaryTests(unittest.TestCase):
    def controller(self):
        from src.desktop_updates import DesktopUpdates
        obj=object.__new__(DesktopUpdates)
        obj.app=NS(closing=False,launch_pending=False,recovery_pending=False,
            process=Mock(),_send_control=Mock(),_append=Mock(),automation_requested=True)
        obj.app.process.poll.return_value=None
        obj.armed=True;obj.stop_sent=False;obj._handoff=Mock();obj.status=Mock()
        return obj

    def test_running_worker_only_receives_stop_after_game_once(self):
        controller=self.controller();controller.tick();controller.tick()
        controller.app._send_control.assert_called_once_with('stop_after_game')
        controller._handoff.assert_not_called()
        self.assertTrue(controller.app.automation_requested)
        controller.app.process=None;controller.tick()
        controller._handoff.assert_called_once()

    def test_worker_crash_does_not_resume_unknown_live_game(self):
        controller=self.controller();controller.worker_exited(1)
        self.assertFalse(controller.armed);self.assertFalse(controller.app.automation_requested)
        controller._handoff.assert_not_called()

    def test_client_binding_is_not_changed_while_launch_pending(self):
        controller=self.controller();controller.app.launch_pending=True;controller.tick()
        controller.app._send_control.assert_not_called();controller._handoff.assert_not_called()

    def finished_app(self):
        return NS(last_schedule_key=None,root=Mock(),updates=NS(status=Mock()),_append=Mock(),
            applied_schedule_enabled=True,applied_daily_start='00:00',applied_daily_end='00:00',
            game_exe=NS(get=lambda:'game'),_start=Mock())

    def test_handoff_preserves_manual_stop_and_does_not_even_query_clients(self):
        from src.desktop_updates import finish_handoff
        app=self.finished_app()
        with patch('src.desktop_updates.atomic_json'),patch('src.client_binding.clients_for_executable') as clients:
            finish_handoff(app,dict(staged={},resume=False))
        clients.assert_not_called();app.root.after.assert_not_called();app._start.assert_not_called()

    def test_handoff_resumes_only_the_original_game_pid(self):
        from src.desktop_updates import finish_handoff
        for actual_pid,expected in ((44,False),(55,True)):
            app=self.finished_app()
            packet=dict(staged={},resume=True,game_executable='game',game_pid=55)
            with patch('src.desktop_updates.atomic_json'),patch('src.client_binding.clients_for_executable',return_value=[NS(pid=actual_pid)]):
                finish_handoff(app,packet)
            self.assertEqual(app.root.after.called,expected)
            if expected:
                app.root.after.call_args.args[1]()
                app._start.assert_called_once_with(scheduled=False,schedule_key=None)

    def test_handoff_cannot_restart_an_expired_schedule(self):
        from src.desktop_updates import finish_handoff
        app=self.finished_app()
        packet=dict(staged={},resume=True,game_executable='game',game_pid=55,schedule_key='2020-01-01',last_schedule_key='2020-01-01')
        with patch('src.desktop_updates.atomic_json'),patch('src.client_binding.clients_for_executable') as clients:
            finish_handoff(app,packet)
        app.root.after.assert_not_called();clients.assert_not_called()


class UpdatedShortcutTests(unittest.TestCase):
    def test_original_launcher_only_follows_newer_hash_verified_local_release(self):
        from release_launcher import updated_launcher
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);resources=root/'resources';resources.mkdir()
            atomic_json(resources/'payload-info.json',dict(version='0.3.0-rc8'))
            service=AppUpdateTests();staged=service.staged(folder)
            atomic_json(root/'updates/active.json',staged)
            self.assertEqual(updated_launcher(resources,root),Path(staged['launcher']))
            Path(staged['launcher']).write_bytes(b'modified')
            self.assertIsNone(updated_launcher(resources,root))
