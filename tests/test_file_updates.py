from contextlib import contextmanager
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from src.app_updates import (GithubTransport, UpdateRelease, UpdateService, REPOSITORY,
    atomic_json, validate_staged)
from src.update_files import (assemble, digest, matches, relative_path, validate_index,
    verify_tree, write_download)
from tools.build_update_index import build


class Fixture:
    def __init__(self,root,changed=True,extra=0):
        self.root=Path(root);self.old=self.root/'running/EmberArk';self.old.mkdir(parents=True)
        self.data=self.root/'data';self.output=self.root/'assets';self.version='0.3.0-rc10'
        self.files={'EmberArk/EmberArk.exe':b'new-gui','EmberArk/EmberArkWorker.exe':b'worker',
            'EmberArk/cards.json':b'{}','EmberArk/_internal/runtime.dll':b'runtime'*100,
            'EmberArk/ocr_models/model.pdmodel':b'model'*100,'EmberArk/empty':b''}
        self.files.update({f'EmberArk/test/{i}.txt':b'new' for i in range(extra)})
        archive=self.root/'payload.zip'
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as zipped:
            for name,content in self.files.items():
                zipped.writestr(name,content)
                target=self.old/Path(*name.split('/')[1:]);target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(content)
        if changed:(self.old/'EmberArk.exe').write_bytes(b'old-gui')
        (self.old/'obsolete').write_bytes(b'old')
        info=self.root/'info.json'
        info.write_text(json.dumps(dict(version=self.version,sha256=digest(archive),
            files={k:hashlib.sha256(v).hexdigest() for k,v in self.files.items()})))
        self.index=build(archive,info,self.output);self.requests=[];self.corrupt=False
        self.raw=(self.output/'update-manifest.json').read_bytes()
        self.checksum=hashlib.sha256(self.raw).hexdigest()
        self.base='https://github.com/'+REPOSITORY+'/releases/download/v'+self.version+'/'
        self.outer=dict(schema=1,version=self.version,repository=REPOSITORY,commit='a'*40,run_id='123',
            files={'update-manifest.json':self.checksum,'update-files.zip':digest(archive),
                'HearthBeat-Bot-'+self.version+'.exe':hashlib.sha256(b'full').hexdigest()},
            sizes={'update-manifest.json':len(self.raw),'update-files.zip':archive.stat().st_size})
    @contextmanager
    def ranges(self,start,length):
        self.requests.append((start,length))
        with (self.output/'update-files.zip').open('rb') as source:
            source.seek(start);value=source.read(length)
        yield io.BytesIO(b'bad' if self.corrupt else value)
    def service(self):
        outer=json.dumps(self.outer).encode()
        def asset(name,value):return dict(name=name,size=len(value),digest='sha256:'+hashlib.sha256(value).hexdigest(),browser_download_url=self.base+name)
        release=UpdateRelease(self.version,'a'*40,asset('HearthBeat-Bot-'+self.version+'.exe',b'full'),
            asset('release-manifest.json',outer),'')
        transport=Mock()
        transport.open.side_effect=lambda url:io.BytesIO(outer if url.endswith('release-manifest.json') else self.raw)
        transport.range_open.side_effect=lambda url,start,length,total:self.ranges(start,length)
        return UpdateService(self.data,'0.3.0-rc9',transport,current_application=self.old),release


class FileUpdateTests(unittest.TestCase):
    def prepare_delta(self,f,corrupt=False):
        from tools.build_delta import build_delta
        old=copy.deepcopy(f.index)
        old['version']='0.3.0-rc9'
        for entry in old['files']:
            path=f.old/Path(*entry['path'].split('/')[1:])
            entry['sha256']=digest(path)
        asset=build_delta(f.output,old,f.index)
        raw=asset.read_bytes()
        f.outer['files'][asset.name]=digest(asset)
        f.outer['sizes'][asset.name]=len(raw)
        service,release=f.service()
        regular=service.transport.open.side_effect
        def download(url):
            if url==f.base+asset.name:
                return io.BytesIO(raw[:-1] if corrupt else raw)
            return regular(url)
        service.transport.open.side_effect=download
        return service,release,asset

    def test_300_changes_one_transfer_or_no_legacy_ranges(self):
        with tempfile.TemporaryDirectory() as folder:
            f=Fixture(folder,changed=False,extra=300)
            for path in (f.old/'test').iterdir():
                path.write_bytes(b'old')
            service,release=f.service()
            with patch.object(service,'prepare_full',return_value='full') as full:
                self.assertEqual(service.prepare(release),'full')
                full.assert_called_once()
            self.assertEqual(f.requests,[])
            service,release,asset=self.prepare_delta(f)
            with patch('src.app_updates.verify_prepared_gui'):
                result=service.prepare(release)
            self.assertEqual(result['transfer']['downloaded_files'],300)
            self.assertEqual(result['transfer']['reused_files'],6)
            self.assertEqual([c.args[0] for c in service.transport.open.call_args_list].count(f.base+asset.name),1)
            self.assertEqual(f.requests,[])

    def test_one_delta_for_noncontiguous_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            f=Fixture(folder)
            (f.old/'cards.json').write_bytes(b'old')
            (f.old/'empty').write_bytes(b'old')
            service,release,asset=self.prepare_delta(f)
            with zipfile.ZipFile(asset) as archive:
                self.assertEqual(set(archive.namelist()),{'EmberArk/EmberArk.exe','EmberArk/cards.json','EmberArk/empty'})
            progress=[]
            with patch('src.app_updates.verify_prepared_gui'):
                result=service.prepare(release,progress.append)
                self.assertEqual(result['transfer']['downloaded_files'],3)
                self.assertEqual(result['transfer']['reused_files'],3)
                validate_staged(f.data,result)
                service.prepare(release)
            self.assertEqual(progress,sorted(progress))
            self.assertEqual(progress[-1],100)
            self.assertEqual([c.args[0] for c in service.transport.open.call_args_list].count(f.base+asset.name),1)
            self.assertEqual(f.requests,[])

    def test_invalid_patch_or_wrong_base_falls_back_only_once(self):
        for corrupt in (True,False):
            with self.subTest(corrupt=corrupt),tempfile.TemporaryDirectory() as folder:
                f=Fixture(folder)
                service,release,_=self.prepare_delta(f,corrupt)
                if not corrupt:(f.old/'cards.json').write_bytes(b'bad')
                with patch.object(service,'prepare_full',return_value='full') as full:
                    self.assertEqual(service.prepare(release),'full')
                    full.assert_called_once()
                self.assertFalse(f.requests)
                self.assertFalse(list(f.data.rglob('.delta-staging-*')))

    def test_only_changed_member_downloaded_and_source_never_modified(self):
        with tempfile.TemporaryDirectory() as folder:
            f=Fixture(folder);before={p.relative_to(f.old):digest(p) for p in f.old.rglob('*') if p.is_file()}
            service,release=f.service()
            with patch('src.app_updates.verify_prepared_gui') as probe:
                staged=service.prepare(release)
            probe.assert_called_once();validate_staged(f.data,staged)
            expected=next(e for e in f.index['files'] if e['path']=='EmberArk/EmberArk.exe')
            self.assertEqual(f.requests,[(expected['offset'],expected['compressed_size'])])
            self.assertEqual(staged['transfer']['downloaded_files'],1)
            self.assertEqual(staged['transfer']['reused_files'],len(f.files)-1)
            self.assertFalse((Path(staged['application'])/'obsolete').exists())
            self.assertFalse(list(f.data.rglob('*.exe.part')))
            self.assertEqual(before,{p.relative_to(f.old):digest(p) for p in f.old.rglob('*') if p.is_file()})
            (Path(staged['application'])/'_internal/runtime.dll').write_bytes(b'modified-new-runtime')
            self.assertEqual((f.old/'_internal/runtime.dll').read_bytes(),f.files['EmberArk/_internal/runtime.dll'])
            with self.assertRaises(ValueError):validate_staged(f.data,staged)

    def test_all_unchanged_files_and_cached_new_version_need_no_ranges(self):
        with tempfile.TemporaryDirectory() as folder:
            f=Fixture(folder,changed=False);service,release=f.service()
            with patch('src.app_updates.verify_prepared_gui'):
                staged=service.prepare(release);again=service.prepare(release)
            self.assertEqual(f.requests,[])
            self.assertEqual(staged['transfer']['downloaded_bytes'],0)
            self.assertEqual(again['application'],staged['application'])

    def test_corrupt_local_model_is_downloaded_instead_of_reused(self):
        with tempfile.TemporaryDirectory() as folder:
            f=Fixture(folder,changed=False);(f.old/'ocr_models/model.pdmodel').write_bytes(b'wrong')
            service,release=f.service()
            with patch('src.app_updates.verify_prepared_gui'):staged=service.prepare(release)
            expected=next(e for e in f.index['files'] if 'model.pdmodel' in e['path'])
            self.assertEqual(f.requests,[(expected['offset'],expected['compressed_size'])])
            self.assertEqual(staged['transfer']['downloaded_files'],1)

    def test_corruption_or_gui_failure_falls_back_once_without_partial_staging(self):
        for cause in ('corrupt','GUI','range','index'):
            with self.subTest(cause=cause),tempfile.TemporaryDirectory() as folder:
                f=Fixture(folder);service,release=f.service();f.corrupt=cause=='corrupt'
                if cause=='range':service.transport.range_open.side_effect=OSError('no ranges')
                if cause=='index':f.raw=b'bad'
                with patch('src.app_updates.verify_prepared_gui',side_effect=RuntimeError('bad GUI') if cause=='GUI' else None), \
                        patch.object(service,'prepare_full',return_value={'mode':'full'}) as full:
                    notices=[];result=service.prepare(release,notify=notices.append)
                self.assertEqual(result,{'mode':'full'});full.assert_called_once()
                self.assertTrue(any('回退整包' in n for n in notices))
                self.assertFalse((f.data/'updates/staged.json').exists())
                self.assertFalse(list((f.data/'packages').glob('.delta-staging-*')))

    def test_double_failure_leaves_previous_staged_and_running_version_intact(self):
        with tempfile.TemporaryDirectory() as folder:
            f=Fixture(folder);service,release=f.service();f.corrupt=True
            marker=f.data/'updates/staged.json';atomic_json(marker,{'old':'staged'})
            with patch.object(service,'prepare_full',side_effect=ValueError('full checksum mismatch')):
                with self.assertRaises(ValueError):service.prepare(release)
            self.assertEqual(json.loads(marker.read_text()),{'old':'staged'})
            self.assertEqual((f.old/'EmberArk.exe').read_bytes(),b'old-gui')

    def test_malformed_index_paths_collisions_and_ranges_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            f=Fixture(folder)
            for name in ('../escape','EmberArk/../escape','EmberArk/C:/x','EmberArk/a\\b',
                'EmberArk//x','EmberArk/CON.txt','EmberArk/logs/x','EmberArk/x.','/EmberArk/x'):
                with self.subTest(name=name),self.assertRaises(ValueError):relative_path(name)
            for mutate in (lambda i:i['files'].append(dict(i['files'][0])),
                    lambda i:i['files'][0].update(offset=i['payload_size']),
                    lambda i:i['files'][0].update(compressed_size=-1),
                    lambda i:i['files'][0].update(size=True),
                    lambda i:i['files'][0].update(method=99),
                    lambda i:i['files'].pop(0),
                    lambda i:i['files'][1].update(path='EmberArk/EMBERARK.EXE')):
                index=copy.deepcopy(f.index);mutate(index)
                with self.assertRaises(ValueError):validate_index(index)

    def test_bounded_decompression_rejects_corruption_truncation_and_inflation(self):
        import zlib
        content=b'x'*(3*1024*1024+17);compressor=zlib.compressobj(wbits=-15)
        compressed=compressor.compress(content)+compressor.flush()
        entry=dict(method=8,size=len(content),compressed_size=len(compressed),sha256=hashlib.sha256(content).hexdigest(),path='EmberArk/test')
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/'target';write_download(io.BytesIO(compressed),entry,target)
            self.assertTrue(matches(target,entry))
            for bad,payload in ((entry,compressed[:-1]),(dict(entry,size=1),compressed),
                    (entry,compressed+b'x'),(dict(entry,sha256='0'*64),compressed)):
                with self.assertRaises(ValueError):write_download(io.BytesIO(payload),bad,target)
                self.assertEqual(target.read_bytes(),content)
            self.assertFalse(list(Path(folder).glob('*.part')))

    def test_files_pointer_preserves_legacy_bridge_and_older_shortcut(self):
        from release_launcher import updated_launcher
        from src.desktop_updates import finish_handoff
        from types import SimpleNamespace as NS
        with tempfile.TemporaryDirectory() as folder:
            f=Fixture(folder);service,release=f.service()
            with patch('src.app_updates.verify_prepared_gui'):staged=service.prepare(release)
            legacy=f.data/'updates/active.json';atomic_json(legacy,{'legacy':'keep'})
            app=NS(last_schedule_key=None,root=Mock(),updates=NS(status=Mock()),_append=Mock())
            with patch('src.desktop_updates.user_data_dir',return_value=f.data):finish_handoff(app,dict(staged=staged,resume=False))
            self.assertEqual(json.loads(legacy.read_text()),{'legacy':'keep'})
            resources=f.root/'resources';resources.mkdir();atomic_json(resources/'payload-info.json',dict(version='0.3.0-rc9'))
            self.assertEqual(updated_launcher(resources,f.data),Path(staged['application'])/'EmberArk.exe')
            (Path(staged['manifest'])).write_bytes(b'changed')
            self.assertIsNone(updated_launcher(resources,f.data))


class RangeTransportTests(unittest.TestCase):
    def test_wrong_status_range_encoding_and_redirect_fail_before_body_read(self):
        for status,headers in ((200,{}),(206,{'Content-Range':'bytes 0-1/10'}),
                (206,{'Content-Range':'bytes 0-3/10','Content-Encoding':'gzip'}),
                (206,{'Content-Range':'bytes 0-3/10','Content-Length':'10'}),
                (302,{'Location':'https://evil.invalid/asset'})):
            response=Mock(status_code=status,headers=headers,raw=io.BytesIO(b'body'))
            session=Mock();session.get.return_value=response
            with patch('requests.Session') as factory:
                factory.return_value.__enter__.return_value=session
                with self.assertRaises(ValueError):
                    with GithubTransport().range_open('https://github.com/asset',0,4,10) as stream:stream.read()
            self.assertEqual(response.raw.tell(),0);response.close.assert_called_once()

    def test_exact_206_range_is_streamed_and_closed(self):
        response=Mock(status_code=206,headers={'Content-Range':'bytes 0-3/10','Content-Length':'4'},raw=io.BytesIO(b'body'))
        session=Mock();session.get.return_value=response
        with patch('requests.Session') as factory:
            factory.return_value.__enter__.return_value=session
            with GithubTransport().range_open('https://github.com/asset',0,4,10) as stream:self.assertEqual(stream.read(),b'body')
        self.assertEqual(session.get.call_args.kwargs['headers']['Range'],'bytes=0-3')
        response.close.assert_called_once()
