"""Read cached gold and the GLOBAL reward track; no refresh or claim requests."""
SOURCE = r'''
const mono=Process.getModuleByName('mono-2.0-bdwgc.dll');
const api=(n,r,a)=>new NativeFunction(mono.getExportByName(n),r,a);
const domain=api('mono_get_root_domain','pointer',[])();
if(domain.isNull())throw new Error('account_domain_unavailable');
const thread=api('mono_thread_attach','pointer',['pointer'])(domain);
if(thread.isNull())throw new Error('account_thread_unavailable');
try{
function readAccount(){
 try{
  const images={};
  const visit=new NativeCallback(assembly=>{
   const image=api('mono_assembly_get_image','pointer',['pointer'])(assembly);
   const name=api('mono_image_get_name','pointer',['pointer'])(image).readUtf8String();
   images[name.replace(/\.dll$/,'')]=image;
  },'void',['pointer','pointer']);
  api('mono_assembly_foreach','void',['pointer','pointer'])(visit,ptr(0));
  const image=images['Assembly-CSharp'];
  if(!image)throw new Error('account_assembly_unavailable');
  const classOf=api('mono_object_get_class','pointer',['pointer']);
  const lookup=api('mono_class_get_method_from_name','pointer',['pointer','pointer','int']);
  const findField=api('mono_class_get_field_from_name','pointer',['pointer','pointer']);
  const fieldValue=api('mono_field_get_value_object','pointer',['pointer','pointer','pointer']);
  const unbox=api('mono_object_unbox','pointer',['pointer']);
  function klass(img,ns,name){
   const value=api('mono_class_from_name','pointer',['pointer','pointer','pointer'])(img,Memory.allocUtf8String(ns),Memory.allocUtf8String(name));
   if(value.isNull())throw new Error('account_class_unavailable:'+name);
   return value;
  }
  function invoke(type,name,object,args=[]){
   const method=lookup(type,Memory.allocUtf8String(name),args.length);
   if(method.isNull())throw new Error('account_method_unavailable:'+name);
   const values=Memory.alloc(Math.max(1,args.length)*Process.pointerSize);
   args.forEach((value,i)=>values.add(i*Process.pointerSize).writePointer(value));
   const exception=Memory.alloc(Process.pointerSize);exception.writePointer(ptr(0));
   const value=api('mono_runtime_invoke','pointer',['pointer','pointer','pointer','pointer'])(method,object,values,exception);
   if(!exception.readPointer().isNull()||value.isNull())throw new Error('account_cache_unavailable:'+name);
   return value;
  }
  const call=(obj,name,args=[])=>invoke(classOf(obj),name,obj,args);
  function field(type,name,obj){
   const descriptor=findField(type,Memory.allocUtf8String(name));
   if(descriptor.isNull())throw new Error('account_field_unavailable:'+name);
   const value=fieldValue(domain,descriptor,obj);
   if(value.isNull())throw new Error('account_field_empty:'+name);
   return value;
  }
  const typeObject=type=>api('mono_type_get_object','pointer',['pointer','pointer'])(domain,api('mono_class_get_type','pointer',['pointer'])(type));
  const intValue=obj=>unbox(obj).readS32();
  const result={errors:{}};
  try{
   const serviceImage=images['Blizzard.T5.ServiceLocator'];
   if(!serviceImage)throw new Error('account_services_unavailable');
   const manager=klass(serviceImage,'Blizzard.T5.Services','ServiceManager');
   const locator=invoke(manager,'get_CurrentServiceLocator',ptr(0));
   const currencyType=klass(image,'','CurrencyManager');
   // The existing service getter with includeUninitialized=false is read-only.
   // Do not call GetCurrencyCache, which can create a cache as a side effect.
   const initialized=Memory.alloc(1);initialized.writeU8(0);
   const locatorType=klass(serviceImage,'Blizzard.T5.Services','ServiceLocator');
   const currency=invoke(locatorType,'Get',locator,[typeObject(currencyType),initialized]);
   const caches=field(currencyType,'m_currencyCaches',currency);
   const goldType=klass(image,'','CurrencyType');
   const gold=unbox(field(goldType,'GOLD',ptr(0)));
   const cache=call(caches,'get_Item',[gold]);
   if(!unbox(call(cache,'IsCached')).readU8())throw new Error('gold_not_cached');
   if(!unbox(call(cache,'IsBalanceAvailable')).readU8())throw new Error('gold_balance_unavailable');
   const amount=Number(unbox(call(cache,'get_Amount')).readS64().toString());
   if(!Number.isSafeInteger(amount)||amount<0)throw new Error('gold_balance_invalid');
   result.gold=amount;
  }catch(error){result.errors.gold=String(error);}
  try{
   const managerType=klass(image,'Hearthstone.Progression','RewardTrackManager');
   const manager=invoke(managerType,'Get',ptr(0));
   if(!unbox(call(manager,'get_HasReceivedRewardTracksFromServer')).readU8())throw new Error('reward_track_not_received');
   const tracks=field(managerType,'m_rewardTrackEntries',manager);
   const outer=klass(image,'Assets','Global');
   const iterator=Memory.alloc(Process.pointerSize);iterator.writePointer(ptr(0));
   const next=api('mono_class_get_nested_types','pointer',['pointer','pointer']);
   let enumType=ptr(0),nested;
   while(!(nested=next(outer,iterator)).isNull()){
    if(api('mono_class_get_name','pointer',['pointer'])(nested).readUtf8String()==='RewardTrackType'){enumType=nested;break;}
   }
   if(enumType.isNull())throw new Error('reward_track_type_unavailable');
   const globalKey=unbox(field(enumType,'GLOBAL',ptr(0)));
   const track=call(tracks,'get_Item',[globalKey]);
   const model=call(track,'get_TrackDataModel');
   const trackId=intValue(call(model,'get_RewardTrackId'));
   const level=intValue(call(model,'get_Level'));
   if(trackId<=0||level<0)throw new Error('reward_track_not_ready');
   result.pass_level=level;result.track_id=trackId;
  }catch(error){result.errors.pass_level=String(error);}
  send({account:result});
 }catch(error){send({error:String(error)});}
}
let accountPending=true;
installMainThreadCallback(()=>{if(!accountPending)return;accountPending=false;readAccount();});
armMainThreadCallback();
setTimeout(()=>{if(accountPending){accountPending=false;disarmMainThreadCallback();send({error:'account_main_thread_timeout'});}},2000);
}finally{api('mono_thread_detach','void',['pointer'])(thread);}
'''


def read_account(pid, executable):
    from src.client_cache_reader import read_client_cache
    return read_client_cache(pid, executable, SOURCE)['account']
