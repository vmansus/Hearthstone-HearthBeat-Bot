import hashlib,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import yaml
from tools.check_change_policy import validate_pr,version_key,source_version
from tools.publish_github_release import publish

ROOT=Path(__file__).resolve().parents[1]


class ChangePolicyTests(unittest.TestCase):
    def test_named_conventional_change_and_increasing_version_pass(self):
        validate_pr('codex/github-cicd','ci: enforce protected releases',['ci: enforce protected releases'],'0.3.0-rc4','0.3.0-rc5')
        self.assertLess(version_key('0.3.0-rc9'),version_key('0.3.0-rc10'))
        self.assertLess(version_key('0.3.0-rc10'),version_key('0.3.0'))

    def test_direct_main_vague_commit_and_reused_versions_are_rejected(self):
        cases=[('main','fix: repair startup',['fix: repair startup'],'0.3.0-rc4','0.3.0-rc5'),
               ('fix/startup','update',['fix: repair startup'],'0.3.0-rc4','0.3.0-rc5'),
               ('fix/startup','fix: repair startup',['wip'],'0.3.0-rc4','0.3.0-rc5'),
               ('fix/startup','fix: repair startup',['fix: repair startup'],'0.3.0-rc5','0.3.0-rc5')]
        for args in cases:
            with self.subTest(args=args),self.assertRaises(ValueError):validate_pr(*args)

    def test_source_version_is_parsed_without_execution(self):
        self.assertEqual(source_version("raise RuntimeError('do not execute')\nPRODUCT_VERSION='1.2.3-rc1'"),'1.2.3-rc1')
        with self.assertRaises(ValueError):version_key('1.2.3; publish')

    def test_workflow_permissions_and_pinned_actions(self):
        data=yaml.load((ROOT/'.github/workflows/ci.yml').read_text(encoding='utf8'),Loader=yaml.BaseLoader)
        self.assertNotIn('pull_request_target',data['on'])
        self.assertEqual(data['permissions'],{'contents':'read'})
        for job in data['jobs'].values():
            self.assertNotIn('self-hosted',str(job['runs-on']))
            for step in job['steps']:
                if 'uses' in step:self.assertRegex(step['uses'],r'^actions/[^@]+@[0-9a-f]{40}$')
        release=data['jobs']['publish']
        self.assertIn("github.event_name == 'push'",release['if'])
        self.assertIn("github.ref == 'refs/heads/main'",release['if'])
        self.assertEqual(set(release['needs']),{'policy','windows-tests','windows-build'})
        self.assertEqual(release['permissions']['contents'],'write')


class PublishGuardTests(unittest.TestCase):
    def fixture(self,directory):
        root=Path(directory);binary=root/'app.exe';binary.write_bytes(b'original')
        manifest=dict(version='1.2.3-rc1',commit='a'*40,repository='example/repo',run_id='1',files={'app.exe':hashlib.sha256(binary.read_bytes()).hexdigest()})
        (root/'release-manifest.json').write_text(json.dumps(manifest),encoding='utf8')
        values={**manifest['files'],'release-manifest.json':hashlib.sha256((root/'release-manifest.json').read_bytes()).hexdigest()}
        (root/'SHA256SUMS.txt').write_text(''.join(value+'  '+name+'\n' for name,value in values.items()),encoding='utf8')
        return root

    def test_pr_and_other_commit_cannot_publish(self):
        with tempfile.TemporaryDirectory() as directory:
            root=self.fixture(directory)
            with patch.dict(os.environ,GITHUB_REPOSITORY='example/repo',GITHUB_SHA='b'*40,GITHUB_REF='refs/heads/main',GITHUB_EVENT_NAME='push'),patch('tools.publish_github_release.api') as api:
                with self.assertRaises(ValueError):publish(root)
                api.assert_not_called()
            with patch.dict(os.environ,GITHUB_REPOSITORY='example/repo',GITHUB_SHA='a'*40,GITHUB_REF='refs/pull/1/merge',GITHUB_EVENT_NAME='pull_request'),patch('tools.publish_github_release.api') as api:
                with self.assertRaises(ValueError):publish(root)
                api.assert_not_called()

    def test_tampered_artifact_stops_before_github_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            root=self.fixture(directory);(root/'app.exe').write_bytes(b'tampered')
            with patch.dict(os.environ,GITHUB_REPOSITORY='example/repo',GITHUB_SHA='a'*40,GITHUB_REF='refs/heads/main',GITHUB_EVENT_NAME='push',GITHUB_RUN_ID='1'),patch('tools.publish_github_release.api') as api:
                with self.assertRaises(ValueError):publish(root)
                api.assert_not_called()

    def test_game_reference_dlls_are_rejected_by_packaging(self):
        from tools.package_payload import package
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);app=root/'app';(app/'_internal').mkdir(parents=True)
            for name in ('EmberArk.exe','EmberArkWorker.exe'):(app/name).write_bytes(b'app')
            (app/'_internal/Assembly-CSharp.dll').write_bytes(b'build-only contract')
            with patch('tools.package_payload.license_inventory'):
                with self.assertRaisesRegex(ValueError,'may not be bundled'):package(app,root,root,root/'output','1.2.3')

    def test_new_draft_uses_returned_id_when_tag_list_never_contains_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root=self.fixture(directory);assets=[];calls=[]
            draft=dict(id=123,draft=True,tag_name='untagged-temporary',assets=assets,target_commitish='a'*40,name='HearthBeat Bot 1.2.3-rc1')
            def api(endpoint,method='GET',body=None):
                calls.append((endpoint,method,body))
                if endpoint.endswith('?per_page=100'):return []
                if method=='POST':return draft
                if method=='PATCH':
                    self.assertEqual(endpoint,'repos/example/repo/releases/123')
                    self.assertEqual(body['tag_name'],'v1.2.3-rc1')
                    return dict(draft=False,html_url='https://github.com/example/repo/releases/tag/v1.2.3-rc1')
                return draft
            def upload(repository,release_id,path):
                self.assertEqual((repository,release_id),('example/repo',123))
                asset=dict(name=path.name,digest='sha256:'+hashlib.sha256(path.read_bytes()).hexdigest())
                assets.append(asset);return asset
            with patch.dict(os.environ,GITHUB_REPOSITORY='example/repo',GITHUB_SHA='a'*40,GITHUB_REF='refs/heads/main',GITHUB_EVENT_NAME='push',GITHUB_RUN_ID='1'),patch('tools.publish_github_release.api',side_effect=api),patch('tools.publish_github_release.upload_asset',side_effect=upload):
                publish(root)
            self.assertEqual(sum(endpoint.endswith('?per_page=100') for endpoint,_,_ in calls),1)
            self.assertEqual(calls[-1][1],'PATCH')

    def test_bad_uploaded_digest_keeps_draft_unpublished(self):
        with tempfile.TemporaryDirectory() as directory:
            root=self.fixture(directory)
            draft=dict(id=123,draft=True,assets=[],target_commitish='a'*40)
            with patch.dict(os.environ,GITHUB_REPOSITORY='example/repo',GITHUB_SHA='a'*40,GITHUB_REF='refs/heads/main',GITHUB_EVENT_NAME='push',GITHUB_RUN_ID='1'),patch('tools.publish_github_release.api',side_effect=[[],draft]) as api,patch('tools.publish_github_release.upload_asset',return_value=dict(digest='sha256:'+'0'*64)):
                with self.assertRaisesRegex(ValueError,'Uploaded asset hash mismatch'):publish(root)
                self.assertTrue(all(call.args[1]!='PATCH' for call in api.call_args_list if len(call.args)>1))
