import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock,patch

from src.stable_entry import (ENTRY_NAME,atomic_json,register_payload,select_runtime,ensure_entry,
    request_existing,data_directory)


def payload(data,version='0.3.0-rc12'):
    content={'EmberArk/EmberArk.exe':b'GUI '+version.encode(),'EmberArk/EmberArkWorker.exe':b'worker',
        'EmberArk/cards.json':b'{}','EmberArk/entry/'+ENTRY_NAME:b'stable-entry','EmberArk/_internal/library.dll':b'library'}
    key=hashlib.sha256(version.encode()).hexdigest()
    app=Path(data).resolve()/'packages'/(version+'-'+key[:12])/'EmberArk'
    files={}
    for name,value in content.items():
        path=app/Path(*name.split('/')[1:]);path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(value)
        files[name]=hashlib.sha256(value).hexdigest()
    raw=json.dumps(dict(version=version,sha256=key,files=files)).encode()
    record=register_payload(data,app,raw)
    return app,record,raw


class StableEntryTests(unittest.TestCase):
    def test_normal_updates_leave_shortcut_customisations_alone_until_explicit_repair(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory).resolve();app,_,_=payload(data)
            with patch('src.stable_entry.install_shortcuts',return_value=['desktop','programs']) as shortcuts:
                ensure_entry(app,data);shortcuts.reset_mock()
                next_app,_,_=payload(data,'0.3.0-rc13')
                ensure_entry(next_app,data);shortcuts.assert_not_called()
                ensure_entry(next_app,data,repair_shortcuts=True);shortcuts.assert_called_once()

    def test_entry_survives_download_deletion_and_uses_newer_registered_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory).resolve();download=data/'download.exe';download.write_bytes(b'installer')
            old,_,_=payload(data)
            with patch('src.stable_entry.install_shortcuts',return_value=['desktop','programs']):
                entry=ensure_entry(old,data)
            download.unlink()
            self.assertEqual(select_runtime(data)['application'],str(old))
            new,_,_=payload(data,'0.3.0-rc13')
            self.assertEqual(select_runtime(data)['application'],str(new))
            self.assertEqual(Path(entry['launcher']),data/ENTRY_NAME)
            self.assertEqual(Path(entry['launcher']).read_bytes(),b'stable-entry')

    def test_staging_does_not_activate_and_old_manual_install_never_downgrades(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory).resolve();old,_,raw=payload(data)
            new,_,future=payload(data,'0.3.0-rc13')
            register_payload(data,old,raw)
            self.assertEqual(select_runtime(data)['application'],str(new))
            register_payload(data,new,future,activate=False)
            self.assertEqual(select_runtime(data)['application'],str(new))
            atomic_json(data/'entry/current.json',register_payload(data,old,raw,activate=False))
            register_payload(data,new,future,activate=False)
            self.assertEqual(select_runtime(data)['application'],str(old))

    def test_tampered_runtime_is_rejected_instead_of_launched(self):
        with tempfile.TemporaryDirectory() as directory:
            app,_,_=payload(directory)
            (app/'_internal/library.dll').write_bytes(b'corrupt')
            with self.assertRaisesRegex(ValueError,'未找到'):select_runtime(directory)

    def test_locked_entry_keeps_previous_launcher_and_never_stops_processes(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory).resolve();app,_,_=payload(data);target=data/ENTRY_NAME;target.write_bytes(b'previous')
            original=__import__('os').replace
            def locked(source,destination):
                if Path(destination)==target:raise PermissionError('entry in use')
                return original(source,destination)
            with patch('src.stable_entry.os.replace',side_effect=locked),patch('src.stable_entry.time.sleep'), \
                    patch('src.stable_entry.install_shortcuts') as shortcuts:
                with self.assertRaises(PermissionError):ensure_entry(app,data)
            self.assertEqual(target.read_bytes(),b'previous');shortcuts.assert_not_called()
            self.assertFalse(list(data.glob('*.tmp')))

    def test_custom_data_directory_is_remembered_by_fixed_entry(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory).resolve();app,_,_=payload(data)
            with patch('src.stable_entry.install_shortcuts',return_value=[]):ensure_entry(app,data)
            with patch.dict('os.environ',{'EMBERARK_DATA_DIR':''}):
                self.assertEqual(data_directory(data/ENTRY_NAME),data.resolve())

    def test_existing_controller_receives_show_request_without_any_process_launch(self):
        import stable_launcher
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory).resolve();atomic_json(data/'desktop-instance.json',dict(pid=44,created=123.))
            process=NS(create_time=lambda:123.,name=lambda:'EmberArk.exe')
            with patch('psutil.Process',return_value=process),patch('stable_launcher.data_directory',return_value=data), \
                    patch('stable_launcher.select_runtime') as select,patch('stable_launcher.subprocess.Popen') as spawn:
                self.assertEqual(stable_launcher.main([]),0)
            select.assert_not_called();spawn.assert_not_called()
            self.assertEqual(json.loads((data/'desktop-show-request.json').read_text())['pid'],44)

    def test_reused_pid_does_not_receive_window_request(self):
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory).resolve();atomic_json(data/'desktop-instance.json',dict(pid=44,created=123.))
            with patch('psutil.Process',return_value=NS(create_time=lambda:124.,name=lambda:'EmberArk.exe')):
                self.assertFalse(request_existing(data))
            self.assertFalse((data/'desktop-show-request.json').exists())

    def test_shortcuts_point_to_stable_path_and_backup_previous_targets(self):
        from src.stable_entry import install_shortcuts
        with tempfile.TemporaryDirectory() as directory:
            data=Path(directory).resolve();desktop=data/'desktop';programs=data/'programs'
            desktop.mkdir();old=desktop/'HearthBeat Bot.lnk';old.write_bytes(b'old-shortcut')
            links={}
            class Shell:
                def CreateShortcut(self,path):
                    if path not in links:
                        links[path]=NS(TargetPath=str(data/'old.exe'),Arguments='',Save=lambda:None)
                    return links[path]
            with patch('win32com.client.Dispatch',return_value=Shell()):
                paths=install_shortcuts(data,(desktop,programs))
            self.assertEqual(len(paths),2)
            self.assertTrue(list((data/'entry/shortcut-backups').glob('*.lnk')))
            for link in links.values():self.assertEqual(link.TargetPath,str(data/ENTRY_NAME))
