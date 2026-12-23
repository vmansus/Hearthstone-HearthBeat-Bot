"""Descriptor cache semantics and allocations; no client or game assemblies."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from xml.sax.saxutils import escape

HARNESS=r'''
using System;
using System.Diagnostics;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Threading.Tasks;
using EmberArk.UiRead;
class Base {private int hidden=7;}
class Actor:Base {
 public int field=1;
 public bool fail;
 public int Value {get {if(fail)throw new InvalidOperationException("live failure");return field;}}
 public string Pick(string s){return "string";}
 public string Pick(object o){return "object";}
 public string Pick(int n){return "integer";}
 public static string Static(){return "static";}
}
class FieldOnlyType:TypeDelegator {
 public FieldOnlyType(Type type):base(type){}
 public override MethodInfo[] GetMethods(BindingFlags flags){throw new Exception("unrelated methods enumerated");}
}
class Wide {
 public int Read(){return 1;}
 __WIDE_METHODS__
}
class Program {
 const BindingFlags F=BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.Instance|BindingFlags.Static;
 static void Check(bool value,string message){if(!value)throw new Exception(message);}
 static MethodInfo Old(Type type,string name,object[] args){
  foreach(var m in type.GetMethods(F)){
   if(m.Name!=name||m.GetParameters().Length!=args.Length)continue;
   var p=m.GetParameters();bool match=true;
   for(int i=0;i<args.Length;i++)if(args[i]!=null&&!p[i].ParameterType.IsInstanceOfType(args[i]))match=false;
   if(match)return m;
  }return null;
 }
 [MethodImpl(MethodImplOptions.NoInlining)]
 static WeakReference Temporary(){
  var actor=new Actor();ReflectionMetadata.Member(typeof(Actor),"Value");
  ReflectionMetadata.Method(typeof(Actor),"Pick",new object[]{actor});return new WeakReference(actor);
 }
 static void Main(){
  var a=new Actor();var b=new Actor{field=9};
  foreach(object value in new object[]{null,"text",1,new object()}){
   var args=new object[]{value};
   Check(Old(typeof(Actor),"Pick",args)==ReflectionMetadata.Method(typeof(Actor),"Pick",args),"overload ordering changed");
  }
  Check(ReflectionMetadata.Method(typeof(Actor),"missing",new object[0])==null,"missing method changed");
  Check((string)ReflectionMetadata.Method(typeof(Actor),"Static",new object[0]).Invoke(null,null)=="static","static invocation changed");
  var field=(FieldInfo)ReflectionMetadata.Member(typeof(Actor),"hidden");
  Check((int)field.GetValue(a)==7,"private base field lost");
  var property=(PropertyInfo)ReflectionMetadata.Member(typeof(Actor),"Value");
  Check((int)property.GetValue(a)==1&&(int)property.GetValue(b)==9,"targets were cached");
  a.field=12;Check((int)property.GetValue(a)==12,"live values were cached");
  a.fail=true;try{property.GetValue(a);throw new Exception("getter exception swallowed");}
  catch(TargetInvocationException error){Check(error.GetBaseException().Message=="live failure","exception changed");}
  a.fail=false;Check((int)property.GetValue(a)==12,"exception or old value retained");
  Check(ReflectionMetadata.Member(new FieldOnlyType(typeof(Actor)),"field") is FieldInfo,"field lookup resolved unrelated methods");
  var weak=Temporary();GC.Collect();GC.WaitForPendingFinalizers();GC.Collect();
  Check(!weak.IsAlive,"target retained by descriptor cache");
  Parallel.For(0,1000,i=>{var actor=new Actor{field=i};
   Check((int)((PropertyInfo)ReflectionMetadata.Member(typeof(Actor),"Value")).GetValue(actor)==i,"parallel target contaminated");
  });
  var empty=new object[0];var type=typeof(Wide);
  for(int i=0;i<100;i++){Old(type,"Read",empty);ReflectionMetadata.Method(type,"Read",empty);}
  long begin=GC.GetAllocatedBytesForCurrentThread();var clock=Stopwatch.StartNew();
  for(int i=0;i<20000;i++)Old(type,"Read",empty);
  var oldMs=clock.Elapsed.TotalMilliseconds;long oldBytes=GC.GetAllocatedBytesForCurrentThread()-begin;
  begin=GC.GetAllocatedBytesForCurrentThread();clock.Restart();
  for(int i=0;i<20000;i++)ReflectionMetadata.Method(type,"Read",empty);
  var newMs=clock.Elapsed.TotalMilliseconds;long newBytes=GC.GetAllocatedBytesForCurrentThread()-begin;
  Check(oldBytes>0&&newBytes<oldBytes/5,"warm descriptor lookup allocations did not decrease");
  Console.WriteLine("REFLECTION_RESULT:{\"iterations\":20000,\"old_bytes\":"+oldBytes+",\"cached_bytes\":"+newBytes+
   ",\"old_ms\":"+oldMs.ToString(System.Globalization.CultureInfo.InvariantCulture)+",\"cached_ms\":"+
   newMs.ToString(System.Globalization.CultureInfo.InvariantCulture)+",\"semantics_verified\":true}");
 }
}
'''


class ReflectionMetadataTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('dotnet'),'Requires .NET SDK; installed in CI')
    def test_fresh_values_overloads_exceptions_target_lifetime_and_allocations(self):
        source=Path(__file__).resolve().parents[1]/'src/native_ui/ReflectionMetadata.cs'
        with tempfile.TemporaryDirectory(prefix='hearthbeat-metadata-') as directory:
            folder=Path(directory)
            methods='\n'.join('public int Dummy'+str(i)+'(){return '+str(i)+';}' for i in range(128))
            (folder/'Program.cs').write_text(HARNESS.replace('__WIDE_METHODS__',methods),encoding='utf8')
            (folder/'Harness.csproj').write_text('<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup>'
                '<OutputType>Exe</OutputType><TargetFramework>net8.0</TargetFramework></PropertyGroup>'
                '<ItemGroup><Compile Include="'+escape(str(source),{'"':'&quot;'})+'" Link="ReflectionMetadata.cs" />'
                '</ItemGroup></Project>',encoding='utf8')
            env=dict(os.environ,DOTNET_PROCESSOR_COUNT='1')
            result=subprocess.run(['dotnet','run','--project',str(folder/'Harness.csproj'),'-c','Release','--nologo'],
                capture_output=True,text=True,timeout=180,env=env)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            line=next(line for line in result.stdout.splitlines() if line.startswith('REFLECTION_RESULT:'))
            report=json.loads(line.split(':',1)[1]);self.assertTrue(report['semantics_verified'])
            print(line)
