"""Read only the bound client's cached ranked medals; no input or network calls."""
import json
from pathlib import Path
import sys
from threading import Event

SOURCE=r'''
const mono=Process.getModuleByName('mono-2.0-bdwgc.dll');
const api=(n,r,a)=>new NativeFunction(mono.getExportByName(n),r,a);
const domain=api('mono_get_root_domain','pointer',[])();
const thread=api('mono_thread_attach','pointer',['pointer'])(domain);
function readCachedRanks(){
try {
 let image;
 const getImage=api('mono_assembly_get_image','pointer',['pointer']);
 const imageName=api('mono_image_get_name','pointer',['pointer']);
 const visit=new NativeCallback(assembly=>{
  const candidate=getImage(assembly);
  if(imageName(candidate).readUtf8String()==='Assembly-CSharp')image=candidate;
 },'void',['pointer','pointer']);
 api('mono_assembly_foreach','void',['pointer','pointer'])(visit,ptr(0));
 if(!image)throw new Error('rank_assembly_unavailable');
 const lookup=api('mono_class_get_method_from_name','pointer',['pointer','pointer','int']);
 const classOf=api('mono_object_get_class','pointer',['pointer']);
 const field=api('mono_class_get_field_from_name','pointer',['pointer','pointer']);
 const fieldValue=api('mono_field_get_value_object','pointer',['pointer','pointer','pointer']);
 const runtimeInvoke=api('mono_runtime_invoke','pointer',['pointer','pointer','pointer','pointer']);
 function invoke(klass,name,object,args){
  const method=lookup(klass,Memory.allocUtf8String(name),args.length);
  if(method.isNull())throw new Error('rank_method_unavailable:'+name);
  const values=Memory.alloc(Math.max(1,args.length)*Process.pointerSize);
  args.forEach((value,i)=>values.add(i*Process.pointerSize).writePointer(value));
  const exception=Memory.alloc(Process.pointerSize);exception.writePointer(ptr(0));
  const result=runtimeInvoke(method,object,values,exception);
  if(!exception.readPointer().isNull()||result.isNull())throw new Error('rank_cache_unavailable:'+name);
  return result;
 }
 const cacheClass=api('mono_class_from_name','pointer',['pointer','pointer','pointer'])(
  image,Memory.allocUtf8String(''),Memory.allocUtf8String('NetCache'));
 if(cacheClass.isNull())throw new Error('rank_cache_class_unavailable');
 const cache=invoke(cacheClass,'Get',ptr(0),[]);
 const cacheMap=fieldValue(domain,field(cacheClass,Memory.allocUtf8String('m_netCache')),cache);
 if(cacheMap.isNull())throw new Error('rank_cache_empty');
 const iterator=Memory.alloc(Process.pointerSize);iterator.writePointer(ptr(0));
 const next=api('mono_class_get_nested_types','pointer',['pointer','pointer']);
 let medalClass=ptr(0),nested;
 while(!(nested=next(cacheClass,iterator)).isNull()){
  if(api('mono_class_get_name','pointer',['pointer'])(nested).readUtf8String()==='NetCacheMedalInfo'){
   medalClass=nested;break;
  }
 }
 if(medalClass.isNull())throw new Error('rank_medal_class_unavailable');
 const type=api('mono_type_get_object','pointer',['pointer','pointer'])(
  domain,api('mono_class_get_type','pointer',['pointer'])(medalClass));
 const medal=invoke(classOf(cacheMap),'get_Item',cacheMap,[type]);
 const medals=fieldValue(domain,field(medalClass,Memory.allocUtf8String('MedalData')),medal);
 const unbox=api('mono_object_unbox','pointer',['pointer']);
 const result={};
 for(const [format,mode] of [[1,'wild'],[2,'standard'],[3,'classic'],[4,'twist']]){
  try{
   const key=Memory.alloc(4);key.writeS32(format);
   const data=invoke(classOf(medals),'get_Item',medals,[key]);
   const values={};
   for(const [property,name] of [['StarLevel','star_level'],['Stars','stars'],['LegendRank','legend_rank'],['LeagueId','league_id']]){
    values[name]=unbox(invoke(classOf(data),'get_'+property,data,[])).readS32();
   }
   // Optional protection metadata: absence blocks rank-hold, not statistics.
   try{
    const mgrClass=api('mono_class_from_name','pointer',['pointer','pointer','pointer'])(image,Memory.allocUtf8String(''),Memory.allocUtf8String('RankMgr'));
    const mgr=invoke(mgrClass,'Get',ptr(0),[]);
    const translator=invoke(classOf(mgr),'GetLocalPlayerMedalInfo',mgr,[]);
    const translated=invoke(classOf(translator),'GetCurrentMedal',translator,[key]);
    for(const [property,name] of [['starsPerWin','stars_per_win'],['seasonGames','season_games'],['seasonId','season_id'],['winStreak','win_streak']]){
     const f=field(classOf(translated),Memory.allocUtf8String(property));
     if(f.isNull())throw new Error('rank_hold_field_missing');
     values[name]=unbox(fieldValue(domain,f,translated)).readS32();
    }
    values.max_stars=unbox(invoke(classOf(translated),'GetMaxStarsAtRank',translated,[])).readS32();
    const config=invoke(classOf(translated),'get_RankConfig',translated,[]);
    values.win_streak_threshold=unbox(invoke(classOf(config),'get_WinStreakThreshold',config,[])).readS32();
    const utils=api('mono_class_from_name','pointer',['pointer','pointer','pointer'])(image,Memory.allocUtf8String(''),Memory.allocUtf8String('BnetUtils'));
    const account=invoke(utils,'TryGetGameAccountId',ptr(0),[]);
    const text=invoke(classOf(account),'ToString',account,[]);
    const utf8=api('mono_string_to_utf8','pointer',['pointer'])(text);
    values.account_context=utf8.readUtf8String();api('mono_free','void',['pointer'])(utf8);
   }catch(_){}
   result[mode]=values;
  }catch(_){}
 }
 send({ranks:result});
}catch(error){send({error:String(error)});}
}
let rankImage;
const rankVisit=new NativeCallback(a=>{const i=api('mono_assembly_get_image','pointer',['pointer'])(a);if(api('mono_image_get_name','pointer',['pointer'])(i).readUtf8String()==='Assembly-CSharp')rankImage=i;},'void',['pointer','pointer']);
api('mono_assembly_foreach','void',['pointer','pointer'])(rankVisit,ptr(0));
if(!rankImage)throw new Error('rank_assembly_unavailable');
const scene=api('mono_class_from_name','pointer',['pointer','pointer','pointer'])(rankImage,Memory.allocUtf8String(''),Memory.allocUtf8String('SceneMgr'));
const update=api('mono_class_get_method_from_name','pointer',['pointer','pointer','int'])(scene,Memory.allocUtf8String('Update'),0);
if(update.isNull())throw new Error('rank_main_thread_unavailable');
const code=api('mono_compile_method','pointer',['pointer'])(update);
let rankPending=true;
Interceptor.attach(code,{onLeave(){if(!rankPending)return;rankPending=false;readCachedRanks();}});
api('mono_thread_detach','void',['pointer'])(thread);
setTimeout(()=>{if(rankPending){rankPending=false;send({error:'rank_main_thread_timeout'});}},2000);
'''


def read_ranks(pid,executable):
    import frida,psutil
    actual=Path(psutil.Process(pid).exe()).resolve()
    if actual!=Path(executable).resolve() or actual.name.casefold()!='hearthstone.exe':
        raise ValueError('Rank reader client binding mismatch')
    ready=Event();messages=[]
    session=frida.attach(pid)
    try:
        script=session.create_script(SOURCE)
        def receive(message,data):
            messages.append(message);ready.set()
        script.on('message',receive);script.load()
        if not ready.wait(5):raise TimeoutError('Rank reader did not respond')
    finally:session.detach()
    message=messages[-1]
    if message.get('type')!='send':raise RuntimeError(message.get('description','Rank reader failed'))
    payload=message['payload']
    if payload.get('error'):raise RuntimeError(payload['error'])
    ranks=payload['ranks']
    if not ranks:raise RuntimeError('Rank cache returned no ranked medals')
    import hashlib
    for rank in ranks.values():
        account=rank.pop('account_context',None)
        if account and any(c.isdigit() and c!='0' for c in account):
            rank['account_key']=hashlib.sha256(account.encode('utf8')).hexdigest()
    return ranks


if __name__=='__main__':
    try:print(json.dumps({'ranks':read_ranks(int(sys.argv[1]),sys.argv[2])}))
    except Exception as exc:print(json.dumps({'error':type(exc).__name__+':'+str(exc)}))
