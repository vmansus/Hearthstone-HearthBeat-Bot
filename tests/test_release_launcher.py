import hashlib,json,tempfile,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
from release_launcher import expand_payload,digest


class PayloadTests(unittest.TestCase):
 def make(self,root,members):
  archive=root/'payload.zip'
  with zipfile.ZipFile(archive,'w') as stream:
   for name,value in members.items():stream.writestr(name,value)
  return archive,dict(sha256=digest(archive),files={name:hashlib.sha256(value).hexdigest() for name,value in members.items()})
 def test_complete_payload_extracts_without_external_files(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);archive,info=self.make(root,{'EmberArk/app.bin':b'app','EmberArk/ui/component.dll':b'component'})
   expand_payload(archive,info,root/'cache')
   self.assertEqual((root/'cache/EmberArk/ui/component.dll').read_bytes(),b'component')
 def test_modified_payload_is_rejected_before_cache_creation(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);archive,info=self.make(root,{'EmberArk/app.bin':b'app'});info['sha256']='0'*64
   with self.assertRaisesRegex(ValueError,'校验失败'):expand_payload(archive,info,root/'cache')
   self.assertFalse((root/'cache').exists())
 def test_traversal_windows_drive_and_backslash_paths_are_rejected(self):
  for name in ('../escape','/absolute','C:/escape','EmberArk\\..\\escape'):
   with self.subTest(name=name),tempfile.TemporaryDirectory() as directory:
    root=Path(directory);archive,info=self.make(root,{name:b'bad'})
    with self.assertRaises(ValueError):expand_payload(archive,info,root/'cache')
    self.assertFalse((root/'cache').exists())
 def test_content_hash_is_checked_per_extracted_file(self):
  with tempfile.TemporaryDirectory() as directory:
   root=Path(directory);archive,info=self.make(root,{'EmberArk/app.bin':b'app'});info['files']['EmberArk/app.bin']='0'*64
   with self.assertRaisesRegex(ValueError,'运行文件校验失败'):expand_payload(archive,info,root/'cache')
