"""Exercise production read-only extraction with original fake client objects."""
import shutil,subprocess,tempfile,unittest
from pathlib import Path
from xml.sax.saxutils import escape

HARNESS=r'''
using System;
using System.Collections.Generic;
using System.Reflection;
using EmberArk.UiRead;
namespace UnityEngine { public class Time {public static float time=100;} }
public enum EmoteType {GREETINGS,THANKS,WOW,START,ERROR_NEED_MANA}
public class EmoteHandler {
 public static EmoteHandler s_instance=new EmoteHandler();
 public bool m_emotesShown=false;
 public Dictionary<EmoteType,float> m_timeSinceEmoteFinishedOpposing=new Dictionary<EmoteType,float>();
 public Dictionary<EmoteType,float> m_timeSinceEmoteFinishedFriendly=new Dictionary<EmoteType,float>();
 public bool failCooldown;
 public bool EmoteSpamBlocked(){if(failCooldown)throw new Exception("not initialized");return false;}
}
public class Program {
 static void Check(bool valid,string message){if(!valid)throw new Exception(message);}
 static void Main(){
  var game=new object();var handler=EmoteHandler.s_instance;
  handler.m_timeSinceEmoteFinishedFriendly[EmoteType.THANKS]=0;
  var method=typeof(ReadOnlySnapshot).GetMethod("Emotes",BindingFlags.Static|BindingFlags.NonPublic);
  Func<Dictionary<string,object>> poll=()=> (Dictionary<string,object>)method.Invoke(null,new object[]{null,600,game});
  var closed=poll();Check(!(bool)closed["shown"],"observation opened the menu");
  var packet=(Dictionary<string,object>)closed["opponent"];
  Check(((Dictionary<string,object>)packet["ages"]).Count==0,"friendly speech leaked into opponent events");
  handler.m_timeSinceEmoteFinishedOpposing[EmoteType.GREETINGS]=2;
  handler.m_timeSinceEmoteFinishedOpposing[EmoteType.START]=0;
  handler.m_timeSinceEmoteFinishedOpposing[EmoteType.ERROR_NEED_MANA]=0;
  handler.m_timeSinceEmoteFinishedOpposing[EmoteType.WOW]=float.NaN;
  packet=(Dictionary<string,object>)poll()["opponent"];
  var ages=(Dictionary<string,object>)packet["ages"];
  Check(ages.Count==1&&(double)ages["GREETINGS"]==2,"manual opponent emotes were not filtered correctly");
  Check((double)packet["clock"]==100,"client timer clock was not exposed");
  UnityEngine.Time.time=float.NaN;
  Check(poll()["opponent"]==null,"invalid optional timer invalidated the snapshot");
  handler.failCooldown=true;
  Check((bool)poll()["blocked"],"optional cooldown failure escaped the read-only snapshot");
  Console.WriteLine("Read-only opponent emote extraction passed.");
 }
}
'''

class NativeOpponentEmoteTests(unittest.TestCase):
 @unittest.skipUnless(shutil.which('dotnet'),'Requires .NET SDK; installed in CI')
 def test_closed_menu_exposes_only_manual_opponent_timers(self):
  project=Path(__file__).resolve().parents[1]/'src/native_ui/EmberArk.UiRead.csproj'
  with tempfile.TemporaryDirectory(prefix='hearthbeat-emotes-') as directory:
   folder=Path(directory);(folder/'Program.cs').write_text(HARNESS,encoding='utf8')
   (folder/'Harness.csproj').write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
      '<OutputType>Exe</OutputType><TargetFramework>net8.0</TargetFramework></PropertyGroup>'
      '<ItemGroup><ProjectReference Include="'+escape(str(project),{'"':'&quot;'})+'" /></ItemGroup></Project>',encoding='utf8')
   result=subprocess.run(['dotnet','run','--project',str(folder/'Harness.csproj'),'--configuration','Release','--nologo'],capture_output=True,text=True,timeout=180)
   self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
   self.assertIn('Read-only opponent emote extraction passed.',result.stdout)
