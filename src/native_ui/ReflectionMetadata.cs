// Cache immutable reflection descriptors only. Never retain targets or values.
using System;
using System.Collections.Generic;
using System.Reflection;

namespace EmberArk.UiRead {
 internal static class ReflectionMetadata {
  const BindingFlags F=BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.Instance|BindingFlags.Static;
  const int Limit=256;
  static readonly object Sync=new object();
  static readonly Dictionary<Type,Members> Cache=new Dictionary<Type,Members>();
  static readonly Dictionary<string,Type> Types=new Dictionary<string,Type>();
  sealed class Candidate {
   internal readonly MethodInfo Method;
   internal ParameterInfo[] Parameters;
   internal Candidate(MethodInfo method){Method=method;}
  }
  sealed class Members {
   internal Dictionary<string,List<Candidate>> Methods;
   internal readonly Dictionary<string,MemberInfo> Values=new Dictionary<string,MemberInfo>();
   internal void LoadMethods(Type type){
    if(Methods!=null)return;
    var groups=new Dictionary<string,List<Candidate>>();
    foreach(var method in type.GetMethods(F)){
     if(!groups.TryGetValue(method.Name,out var list))groups[method.Name]=list=new List<Candidate>();
     list.Add(new Candidate(method));
    }
    Methods=groups;
   }
  }
  static Members For(Type type){
   if(!Cache.TryGetValue(type,out var value)){
    if(Cache.Count>=Limit)Cache.Clear();
    Cache[type]=value=new Members();
   }
   return value;
  }
  internal static Type Find(string name){
   lock(Sync){
    if(Types.TryGetValue(name,out var value))return value;
    foreach(var assembly in AppDomain.CurrentDomain.GetAssemblies()){
     value=assembly.GetType(name,false);
     if(value!=null){if(Types.Count>=Limit)Types.Clear();Types[name]=value;return value;}
    }
    // A type may be loaded later during startup: do not cache absence.
    return null;
   }
  }
  internal static MethodInfo Method(Type type,string name,object[] args){
   lock(Sync){
    var metadata=For(type);metadata.LoadMethods(type);
    if(!metadata.Methods.TryGetValue(name,out var methods))return null;
    foreach(var candidate in methods){
     var parameters=candidate.Parameters??(candidate.Parameters=candidate.Method.GetParameters());
     if(parameters.Length!=args.Length)continue;
     bool match=true;
     for(int i=0;i<args.Length;i++)if(args[i]!=null&&!parameters[i].ParameterType.IsInstanceOfType(args[i])){match=false;break;}
     if(match)return candidate.Method;
    }
    return null;
   }
  }
  internal static MemberInfo Member(Type type,string name){
   lock(Sync){
    var values=For(type).Values;
    if(values.TryGetValue(name,out var member))return member;
    for(var current=type;current!=null;current=current.BaseType){
     var property=current.GetProperty(name,F|BindingFlags.DeclaredOnly);
     var field=current.GetField(name,F|BindingFlags.DeclaredOnly);
     if(property!=null||field!=null){member=(MemberInfo)property??field;break;}
    }
    if(values.Count>=Limit)values.Clear();
    values[name]=member;return member;
   }
  }
 }
}
