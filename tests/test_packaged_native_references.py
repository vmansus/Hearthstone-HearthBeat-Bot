import re,unittest,os
from pathlib import Path
class PackagedNativeReferenceTests(unittest.TestCase):
 def test_every_native_reference_has_a_source_build_target(self):
  import xml.etree.ElementTree as ET
  root=Path(__file__).parents[1]
  outputs={node.text+'.dll' for project in (root/'src/native_ui').glob('*.csproj') for node in ET.parse(project).iter('AssemblyName')}
  for path in [root/'desktop_app.py',root/'click.py',*(root/'src').rglob('*.py')]:
   for name in re.findall(r'EmberArk\.(?:SessionTools|UiRead|InputBridge)\.v\d+\.dll',path.read_text(encoding='utf8')):
    self.assertIn(name,outputs,str(path)+': no source target for '+name)
 @unittest.skipUnless(os.environ.get('EMBERARK_VERIFY_NATIVE')=='1','Set EMBERARK_VERIFY_NATIVE=1 after building native components')
 def test_every_production_native_reference_is_shipped(self):
  root=Path(__file__).parents[1]
  for path in [root/'desktop_app.py',root/'click.py',*(root/'src').rglob('*.py')]:
   for name in re.findall(r'EmberArk\.(?:SessionTools|UiRead|InputBridge)\.v\d+\.dll',path.read_text(encoding='utf8')):
    self.assertTrue((root/'ui'/name).is_file(),str(path)+': '+name+' missing from shipped UI components')
