// Read-only queries, invoked on the game's existing main thread. No input calls.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Reflection;
using System.Text;

namespace EmberArk.UiRead
{
    public static partial class ReadOnlySnapshot
    {
        static readonly BindingFlags Flags=BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.Instance|BindingFlags.Static;
        static readonly Dictionary<string,Type> Types=new Dictionary<string,Type>();
        static Type Find(string name) {
            if(Types.TryGetValue(name,out var type))return type;
            foreach(var assembly in AppDomain.CurrentDomain.GetAssemblies()) {
                type=assembly.GetType(name,false);if(type!=null){Types[name]=type;return type;}
            }
            return null;
        }
        static object Call(object value,string name,params object[] args) {
            if(value==null)return null;
            var type=value as Type??value.GetType();
            foreach(var method in type.GetMethods(Flags)) {
                if(method.Name!=name||method.GetParameters().Length!=args.Length)continue;
                var parameters=method.GetParameters();bool match=true;
                for(int i=0;i<args.Length;i++)if(args[i]!=null&&!parameters[i].ParameterType.IsInstanceOfType(args[i]))match=false;
                if(match) {
                    try{return method.Invoke(value is Type?null:value,args);}
                    catch(TargetInvocationException error){if(!error.Data.Contains("query"))error.Data["query"]=type.FullName+"."+name;throw;}
                }
            }
            return null;
        }
        static object Get(object value,string name) {
            if(value==null)return null;
            var type=value as Type??value.GetType();var target=value is Type?null:value;
            PropertyInfo property=null;FieldInfo field=null;
            for(var current=type;current!=null;current=current.BaseType) {
                property=current.GetProperty(name,Flags|BindingFlags.DeclaredOnly);
                field=current.GetField(name,Flags|BindingFlags.DeclaredOnly);
                if(property!=null||field!=null)break;
            }
            try{return property!=null?property.GetValue(target,null):field?.GetValue(target);}
            catch(Exception error){
                // Unity retains managed wrappers after the native actor has
                // been destroyed. A stale optional HUD must not blank the
                // complete gameplay snapshot or become an actionable target.
                var cause=error.GetBaseException();
                if((name=="gameObject"||name=="transform"||name=="activeInHierarchy"||name=="activeSelf"||name=="enabled")
                    &&(property?.DeclaringType?.FullName??"").StartsWith("UnityEngine.")
                    &&(cause is NullReferenceException||cause.GetType().FullName=="UnityEngine.MissingReferenceException"))return null;
                throw;
            }
        }
        static object TryCall(object value,string name,params object[] args) {
            try{return Call(value,name,args);}catch(TargetInvocationException){return null;}
        }
        static int Int(object value){return value==null?0:Convert.ToInt32(value,CultureInfo.InvariantCulture);}
        static bool Yes(object value){return value!=null&&Convert.ToBoolean(value,CultureInfo.InvariantCulture);}
        static object Tag(object entity,string name) {
            var type=Find("GAME_TAG");if(type==null||!Enum.IsDefined(type,name))return null;
            return Call(entity,"GetTag",Enum.Parse(type,name));
        }
        static IEnumerable Each(object value){return value as IEnumerable??new object[0];}
        static List<string> EntityIds(object values) {
            var result=new List<string>();
            foreach(var item in Each(values)) {
                var value=Call(item,"GetEntityId")??Get(item,"ID")??item;
                int id;if(value!=null&&Int32.TryParse(Convert.ToString(value,CultureInfo.InvariantCulture),out id))result.Add(id.ToString(CultureInfo.InvariantCulture));
            }
            return result;
        }
        static object Singleton(string name){return Call(Find(name),"Get");}
        public static string CollectionCounts(string ids) {
            try {
                var requested=ids.Split(',');if(requested.Length>256)throw new ArgumentException("too_many_card_ids");
                var manager=Singleton("CollectionManager");if(manager==null)throw new InvalidOperationException("collection_not_ready");
                var counts=new Dictionary<string,object>();
                foreach(var id in requested) {
                    if(id.Length==0)continue;
                    foreach(char c in id)if(!Char.IsLetterOrDigit(c)&&c!='_')throw new ArgumentException("invalid_card_id");
                    counts[id]=Call(manager,"GetTotalOwnedCount",id)??0;
                }
                return Json(new Dictionary<string,object>{{"read_only",true},{"operation","collection_counts"},{"counts",counts}});
            }catch(Exception e){return Json(new Dictionary<string,object>{{"error",e.GetBaseException().Message}});}
        }
        static Dictionary<string,object> Point(object component,object camera,int height) {
            var position=Get(Get(component,"transform"),"position");
            if(position==null||camera==null)return null;
            var screen=Call(camera,"WorldToScreenPoint",position);
            return new Dictionary<string,object>{{"x",Get(screen,"x")},{"y",height-Convert.ToSingle(Get(screen,"y"))},{"z",Get(screen,"z")}};
        }
        static Dictionary<string,object> Card(object card,object camera,int height) {
            if(card==null)return null;
            var entity=Call(card,"GetEntity");if(entity==null){entity=card;card=Call(entity,"GetCard");}
            if(entity==null||card==null)return null;
            var actor=Call(card,"GetActor");
            var gameObject=Get(actor,"gameObject");
            var data=new Dictionary<string,object>{
                {"entity_id",Convert.ToString(Call(entity,"GetEntityId"),CultureInfo.InvariantCulture)},
                {"card_id",Call(entity,"GetCardId")},{"zone",Convert.ToString(Call(entity,"GetZone"))},
                {"name",Call(entity,"GetName")},{"cost",Call(entity,"GetCost")},
                {"card_type",Convert.ToString(Call(entity,"GetCardType"))},
                {"forged",Tag(entity,"FORGED")},{"exhausted",Tag(entity,"EXHAUSTED")},
                {"preparing",Tag(entity,"PREPARING")},{"prepared",Tag(entity,"PREPARED")},
                {"creator",Tag(entity,"CREATOR")},{"assembled",Tag(entity,"ASSEMBLED_MINION")},
                {"attack",Tag(entity,"ATK")},{"health",Tag(entity,"HEALTH")},
                {"damage",Tag(entity,"DAMAGE")},{"divine_shield",Tag(entity,"DIVINE_SHIELD")},
                {"magnetic",Tag(entity,"MAGNETIC")},{"old_god",Tag(entity,"OLD_GOD")},
                {"hand_target",TryCall(entity,"HasHandTarget")},
                {"choose_both",Tag(entity,"CHOOSE_BOTH")},
                {"position",Call(entity,"GetZonePosition")},
                {"point",Point(actor??card,camera,height)},
                {"active",gameObject!=null&&Yes(Get(gameObject,"activeInHierarchy"))}
            };
            if(Convert.ToString(data["zone"])=="HAND")AddHandHitData(data,card,camera,height);
            var game=Singleton("GameState");
            if(Yes(TryCall(Singleton("InputManager"),"HasPendingChoiceTarget"))) {
                var ids=EntityIds(Get(Call(Singleton("ChoiceCardMgr"),"GetFriendlyChoiceState"),"m_entityIDs"));
                if(ids.Count==0)ids=EntityIds(Get(Call(game,"GetFriendlyEntityChoices"),"Entities"));
                var excluded=EntityIds(Get(Call(game,"GetFriendlyEntityChoices"),"UnchoosableEntities"));
                ids.RemoveAll(id=>excluded.Contains(id));
                if(ids.Count>0)data["target_legal"]=ids.Contains(Convert.ToString(Call(entity,"GetEntityId")));
            } else if(Yes(Call(game,"IsInTargetMode")))data["target_legal"]=TryCall(game,"IsValidOptionTarget",entity,false);
            if(Int(Tag(entity,"TITAN"))>0||Int(Tag(entity,"OLD_GOD"))>0)data["abilities_used"]=new[]{
                Int(Tag(entity,"ACTIVATABLE_MINION_ABILITY_USED_1")),Int(Tag(entity,"ACTIVATABLE_MINION_ABILITY_USED_2")),
                Int(Tag(entity,"ACTIVATABLE_MINION_ABILITY_USED_3")),Int(Tag(entity,"ACTIVATABLE_MINION_ABILITY_USED_4"))};
            if(Int(Tag(entity,"STARSHIP"))>0){data["starship"]=true;data["launchpad"]=Int(Tag(entity,"LAUNCHPAD"));data["dormant"]=Int(Tag(entity,"DORMANT"));}
            if(Convert.ToString(Call(entity,"GetZone"))=="PLAY") {
                var enchantments=new List<object>();
                foreach(var item in Each(Call(entity,"GetEnchantments"))) {
                    var enchantment=Get(item,"Value")??item;
                    if(enchantment is int)enchantment=Call(Singleton("GameState"),"GetEntity",enchantment);
                    if(enchantment==null)continue;
                    enchantments.Add(new Dictionary<string,object>{{"entity_id",Convert.ToString(Call(enchantment,"GetEntityId"))},{"card_id",Call(enchantment,"GetCardId")},{"creator",Tag(enchantment,"CREATOR")},{"attached",Tag(enchantment,"ATTACHED")}});
                }
                data["enchantments"]=enchantments;
            }
            return data;
        }
        static void AddHandHitData(Dictionary<string,object> data,object card,object camera,int height) {
            var standin=TryCall(TryCall(card,"GetZone"),"GetStandIn",card);
            var linked=Get(standin,"linkedCard");
            var expected=Convert.ToString(TryCall(TryCall(card,"GetEntity"),"GetEntityId"));
            var actual=Convert.ToString(TryCall(TryCall(linked,"GetEntity"),"GetEntityId"));
            var collider=Get(standin,"standInCollider")??TryCall(standin,"GetComponent",Find("UnityEngine.Collider"));
            bool active=standin!=null&&Yes(Get(Get(standin,"gameObject"),"activeInHierarchy"));
            data["hand_standin_active"]=active;
            data["hand_hit_point"]=active&&expected!=""&&expected==actual&&Yes(Get(collider,"enabled"))?BoundsPoint(collider,camera,height):null;
        }
        static void AddChoiceHitData(Dictionary<string,object> data,object card,object camera,int height) {
            var actor=TryCall(card,"GetActor");var collider=TryCall(actor,"GetCollider");
            data["actor_instance"]=TryCall(actor,"GetInstanceID");
            data["hit_point"]=Yes(Get(collider,"enabled"))?BoundsPoint(collider,camera,height):null;
        }
        static List<object> Cards(object values,object camera,int height) {
            var result=new List<object>();foreach(var card in Each(values)){var data=Card(card,camera,height);if(data!=null)result.Add(data);}return result;
        }
        static Dictionary<string,object> Button(object button,object camera,int height) {
            if(button==null)return null;
            return new Dictionary<string,object>{{"active",Yes(Get(Get(button,"gameObject")??button,"activeInHierarchy"))},{"point",Point(button,camera,height)}};
        }
        static object BoundsPoint(object collider,object camera,int height) {
            var center=Get(Get(collider,"bounds"),"center");if(center==null||camera==null)return null;
            var p=Call(camera,"WorldToScreenPoint",center);
            return new Dictionary<string,object>{{"x",Get(p,"x")},{"y",height-Convert.ToSingle(Get(p,"y"))},{"z",Get(p,"z")}};
        }
        static Dictionary<string,object> HitButton(object button,object camera,int height) {
            var gameObject=Get(button,"gameObject");
            if(gameObject==null)return new Dictionary<string,object>{{"active",false},{"point",null}};
            var collider=Call(button,"GetComponent",Find("UnityEngine.Collider"));
            bool active=Yes(Get(gameObject,"activeInHierarchy"))&&Yes(Get(collider,"enabled"));
            return new Dictionary<string,object>{{"active",active},{"point",active?BoundsPoint(collider,camera,height):null}};
        }
        static object Assemble(object camera,int height,object game) {
            // Get() creates the HUD when absent; inspecting the existing field is read-only.
            var manager=Get(Find("AssembleUIManager"),"m_instance");var state=Get(manager,"m_cachedChoiceState");
            int id=Int(Get(state,"m_choiceID"));if(id<=0)id=Int(Get(Call(game,"GetFriendlyEntityChoices"),"ID"));
            bool shown=Yes(Get(manager,"m_isShowingAssembleUI"))&&!Yes(Get(manager,"m_choicesConcealed"))&&!Yes(Get(manager,"m_isPerformingOutroSequence"))&&Yes(Get(Get(Get(manager,"m_rootTransform"),"gameObject"),"activeInHierarchy"));
            var result=new Dictionary<string,object>{{"shown",shown},{"id",id},{"source",Get(state,"m_sourceEntityId")},{"closing",Yes(Get(manager,"m_isPerformingOutroSequence"))},{"submitted",Yes(Get(manager,"m_hasClickedAssembleButton"))}};
            if(!shown)return result;
            var cards=Get(state,"m_cards") as IList;var options=new List<object>();int index=0;
            foreach(var pair in Each(Get(manager,"m_assembleCardProperties"))) {
                foreach(var field in new[]{"m_choiceFirstHalfButton","m_choiceSecondHalfButton"}) {
                    var button=HitButton(Get(pair,field),camera,height);
                    var entity=cards!=null&&index<cards.Count?Call(cards[index],"GetEntity"):null;
                    button["index"]=index+1;button["entity_id"]=Convert.ToString(Call(entity,"GetEntityId"),CultureInfo.InvariantCulture);button["card_id"]=Call(entity,"GetCardId");
                    options.Add(button);index++;
                }
            }
            result["options"]=options;result["target"]=Card(Get(manager,"m_assembleTarget"),camera,height);
            result["selected_id"]=Convert.ToString(Call(Get(manager,"m_currentAssembleChoice"),"GetEntityId"),CultureInfo.InvariantCulture);
            result["confirm"]=HitButton(Get(manager,"m_confirmAssembleChoiceButton"),camera,height);
            return result;
        }
        static object Rewind(object camera,int height,object game) {
            // Inspect the existing HUD. Get() would instantiate it when absent.
            var type=Find("RewindUIManager");var manager=Get(type,"m_instance");
            bool shown=Yes(Get(type,"IsShowingRewindUI"))&&Yes(Get(Get(manager,"gameObject"),"activeInHierarchy"));
            var result=new Dictionary<string,object>{{"shown",shown}};
            if(!shown)return result;
            result["id"]=Int(Get(Call(game,"GetFriendlyEntityChoices"),"ID"));
            result["closing"]=Convert.ToString(Call(Get(manager,"m_rewindChoiceSpell"),"GetActiveState"))=="ACTION"
                ||Convert.ToString(Call(Get(manager,"m_keepChoiceSpell"),"GetActiveState"))=="ACTION";
            var options=new List<object>();
            foreach(var entry in new[]{new[]{"m_rewindButton","m_rewindChoiceEntity"},new[]{"m_keepButton","m_keepChoiceEntity"}}) {
                var entity=Get(manager,entry[1]);var button=HitButton(Get(manager,entry[0]),camera,height);
                button["entity_id"]=Convert.ToString(Call(entity,"GetEntityId"),CultureInfo.InvariantCulture);
                button["card_id"]=Call(entity,"GetCardId");options.Add(button);
            }
            result["options"]=options;return result;
        }
        static object StarshipHud(object camera,int height,object choice) {
            var manager=Get(Find("StarshipHUDManager"),"m_instance");
            bool alive=Yes(Call(Find("UnityEngine.Object"),"op_Implicit",manager));
            if(!alive)return new Dictionary<string,object>{{"shown",false}};
            var state=Call(choice,"GetFriendlyChoiceState");var button=Get(manager,"m_launchButton");
            var launch=HitButton(button,camera,height);var point=launch!=null&&launch.ContainsKey("point")?launch["point"] as Dictionary<string,object>:null;
            int width=Int(Get(Find("UnityEngine.Screen"),"width"));
            bool visible=point!=null&&Convert.ToSingle(point["z"])>0&&Convert.ToSingle(point["x"])>=0&&Convert.ToSingle(point["x"])<width&&Convert.ToSingle(point["y"])>=0&&Convert.ToSingle(point["y"])<height;
            string launchId=null;
            foreach(var c in Each(Get(state,"m_cards"))){var entity=Call(c,"GetEntity");if(Convert.ToString(Call(entity,"GetCardId"))=="GDB_905")launchId=Convert.ToString(Call(entity,"GetEntityId"),CultureInfo.InvariantCulture);}
            bool shown=alive&&state!=null&&launchId!=null&&visible&&!Yes(Get(manager,"m_isBiengDestroyed"))&&Yes(Get(Get(manager,"gameObject"),"activeInHierarchy"))&&Yes(Get(Get(manager,"m_buttonDashboard"),"activeInHierarchy"));
            var result=new Dictionary<string,object>{{"shown",shown}};
            if(!shown)return result;
            result["source_id"]=Convert.ToString(Get(state,"m_sourceEntityId"),CultureInfo.InvariantCulture);
            result["friendly"]=Get(state,"m_isFriendly");
            result["launch_entity_id"]=launchId;
            result["can_launch"]=Yes(Get(Get(manager,"m_launchButtonActiveMesh"),"activeInHierarchy"));
            result["launch"]=launch;
            return result;
        }
        static object OpponentEmoteTimes(object handler,object game) {
            try {
                var map=Get(handler,"m_timeSinceEmoteFinishedOpposing");
                var clock=Get(Find("UnityEngine.Time"),"time");
                if(map==null||clock==null)return null;
                double timestamp=Convert.ToDouble(clock,CultureInfo.InvariantCulture);
                if(Double.IsNaN(timestamp)||Double.IsInfinity(timestamp))return null;
                var ages=new Dictionary<string,object>();
                foreach(var pair in Each(map)) {
                    string kind=Convert.ToString(Get(pair,"Key"));
                    if(kind!="GREETINGS"&&kind!="WELL_PLAYED"&&kind!="THANKS"&&kind!="WOW"&&kind!="OOPS"&&kind!="THREATEN")continue;
                    var value=Get(pair,"Value");if(value==null)continue;
                    double age=Convert.ToDouble(value,CultureInfo.InvariantCulture);
                    if(!Double.IsNaN(age)&&!Double.IsInfinity(age)&&age>=0&&age<=30)ages[kind]=age;
                }
                return new Dictionary<string,object>{{"instance",(game==null?0:game.GetHashCode())+":"+handler.GetHashCode()},
                    {"clock",timestamp},{"ages",ages}};
            }catch{return null;} // Optional observation must not invalidate the gameplay snapshot.
        }
        static object Emotes(object camera,int height,object game) {
            var handler=Get(Find("EmoteHandler"),"s_instance");
            bool shown=Yes(Get(handler,"m_emotesShown"));
            var result=new Dictionary<string,object>{{"shown",shown}};
            result["opponent"]=OpponentEmoteTimes(handler,game);
            result["blocked"]=TryCall(handler,"EmoteSpamBlocked") is bool blocked?blocked:true;
            if(!shown)return result;
            var buttons=new List<object>();
            foreach(var option in Each(Get(handler,"m_availableEmotes"))) {
                var button=HitButton(option,camera,height);
                button["type"]=Convert.ToString(Get(option,"m_EmoteType"));buttons.Add(button);
            }
            result["options"]=buttons;return result;
        }
        public static string Take() {
            try {
                var game=Singleton("GameState");var choice=Singleton("ChoiceCardMgr");var input=Singleton("InputManager");
                var camera=Get(Find("UnityEngine.Camera"),"main");
                int width=Int(Get(Find("UnityEngine.Screen"),"width")),height=Int(Get(Find("UnityEngine.Screen"),"height"));
                var result=new Dictionary<string,object>{{"schema",1},{"width",width},{"height",height},{"read_only",true}};
                if(game==null){result["game_ready"]=false;return Json(result);}
                if(Yes(TryCall(Singleton("GameMgr"),"IsBattlegrounds"))&&Yes(TryCall(Singleton("MulliganManager"),"IsMulliganActive")))
                    return Json(BaconMulligan(game,input,camera,width,height));
                result["game_ready"]=true;result["is_my_turn"]=Call(game,"IsFriendlySidePlayerTurn");
                result["game_type"]=Convert.ToString(Call(Singleton("GameMgr"),"GetGameType"));
                result["input_enabled"]=Call(input,"IsInputEnabled");
#if INPUT_DIAGNOSTICS
                result["input_diagnostics"]=InputDiagnostics();
#endif
                result["game_busy"]=Call(game,"IsBusy");
                var endTurn=Singleton("EndTurnButton");
                result["end_turn_ready"]=(Yes(Call(endTurn,"IsInNMPState"))||Yes(Call(endTurn,"IsInYouHavePlaysState")))&&!Yes(Call(endTurn,"IsInputBlocked"));
                result["end_turn"]=Button(Call(endTurn,"GetButtonContainer"),camera,height);
                result["target_mode"]=Call(game,"IsInTargetMode");
                var selectedTarget=TryCall(game,"GetSelectedOptionTarget");
                result["selected_target"]=Call(selectedTarget,"GetEntityId")??Get(selectedTarget,"ID")??selectedTarget;
                result["pending_choice_target"]=TryCall(input,"HasPendingChoiceTarget");
                result["response_mode"]=Convert.ToString(TryCall(game,"GetResponseMode"));
                result["suboption_pending"]=TryCall(choice,"IsWaitingToShowSubOptions");
                result["moused_entity_id"]=Convert.ToString(Call(Call(Call(input,"GetMousedOverCard"),"GetEntity"),"GetEntityId"),CultureInfo.InvariantCulture);
                if(Convert.ToString(result["moused_entity_id"])==""&&Yes(result["input_enabled"])&&Yes(result["is_my_turn"]))
                    result["input_diagnostics"]=CardInputHit();
                result["selected_source"]=Convert.ToString(Get(Get(Call(game,"GetSelectedNetworkOption"),"Main"),"ID"),CultureInfo.InvariantCulture);
                result["selected_suboption"]=Convert.ToString(Get(Call(game,"GetSelectedNetworkSubOption"),"ID"),CultureInfo.InvariantCulture);
                var heldCard=Call(input,"GetHeldCard");
                result["held_card"]=Card(heldCard,camera,height);
                var inputMouse=Call(Find("InputCollection"),"GetMousePosition");
                result["input_mouse"]=new Dictionary<string,object>{{"x",Get(inputMouse,"x")},{"y",Get(inputMouse,"y")}};
                result["held_in_deck_action_area"]=Call(heldCard,"IsInDeckActionArea");
                var player=Call(game,"GetFriendlySidePlayer");
                result["choose_both"]=Tag(Call(player,"GetEntity")??player,"CHOOSE_BOTH");
                result["hand"]=Cards(Call(Call(player,"GetHandZone"),"GetCards"),camera,height);
                result["board"]=Cards(Call(Call(player,"GetBattlefieldZone"),"GetCards"),camera,height);
                var magneticSources=new List<Dictionary<string,object>>();
                foreach(Dictionary<string,object> c in (List<object>)result["hand"])if(Int(c["magnetic"])>0)magneticSources.Add(c);
                if(magneticSources.Count>0)foreach(Dictionary<string,object> host in (List<object>)result["board"]) {
                    var compatible=new List<string>();var hostEntity=Call(game,"GetEntity",Int32.Parse((string)host["entity_id"],CultureInfo.InvariantCulture));
                    foreach(var source in magneticSources) {
                        var sourceEntity=Call(game,"GetEntity",Int32.Parse((string)source["entity_id"],CultureInfo.InvariantCulture));
                        if(Yes(TryCall(hostEntity,"CanBeMagnitizedBy",sourceEntity)))compatible.Add((string)source["entity_id"]);
                    }
                    host["magnetic_sources"]=compatible;
                }
                result["hero"]=Card(Call(player,"GetHero"),camera,height);
                result["power"]=Card(Call(player,"GetHeroPower"),camera,height);
                var opposing=Call(game,"GetOpposingSidePlayer");
                result["battlegrounds"]=Battlegrounds(game,player,opposing,camera,height);
                result["enemy_board"]=Cards(Call(Call(opposing,"GetBattlefieldZone"),"GetCards"),camera,height);
                result["enemy_hero"]=Card(Call(opposing,"GetHero"),camera,height);
                var deck=Call(player,"GetDeckZone");
                result["deck_point"]=Point(Call(deck,"GetTopOfDeckBoneForThickness"),camera,height);
                result["deck_action_point"]=BoundsPoint(Call(Singleton("Board"),"FindCollider","DeckActionArea"),camera,height);
                var deckIds=new List<object>();foreach(var c in Each(Call(deck,"GetCards")))deckIds.Add(Convert.ToString(Call(Call(c,"GetEntity"),"GetEntityId"),CultureInfo.InvariantCulture));
                result["deck_entity_ids"]=deckIds;
                var answered=new List<object>();foreach(var id in Each(Get(game,"m_answeredChoiceIds")))answered.Add(id);
                result["answered_choice_ids"]=answered;
                var options=Call(game,"GetOptionsPacket");
                result["option_id"]=Get(options,"ID");
                var optionList=new List<object>();int optionIndex=0;
                foreach(var option in Each(Get(options,"List"))) {
                    var main=Get(option,"Main");var subs=new List<object>();
                    foreach(var subOption in Each(Get(option,"Subs")))subs.Add(new Dictionary<string,object>{{"entity_id",Convert.ToString(Get(subOption,"ID"),CultureInfo.InvariantCulture)},{"keyword",Convert.ToString(Get(subOption,"PowerKeyword"))},{"error",Convert.ToString(Get(Get(subOption,"PlayErrorInfo"),"PlayError"))}});
                    var targets=new List<object>();foreach(var target in Each(Get(main,"Targets")))if(Convert.ToString(Get(Get(target,"PlayErrorInfo"),"PlayError"))=="NONE")targets.Add(Convert.ToString(Get(target,"ID"),CultureInfo.InvariantCulture));
                    optionList.Add(new Dictionary<string,object>{{"index",optionIndex++},{"type",Convert.ToString(Get(option,"Type"))},{"entity_id",Convert.ToString(Get(main,"ID"),CultureInfo.InvariantCulture)},{"keyword",Convert.ToString(Get(main,"PowerKeyword"))},{"error",Convert.ToString(Get(Get(main,"PlayErrorInfo"),"PlayError"))},{"subs",subs},{"targets",targets}});
                }
                result["options"]=optionList;
                var state=Call(choice,"GetFriendlyChoiceState");var network=Call(game,"GetFriendlyEntityChoices");
                object choiceSource=Get(state,"m_sourceEntityId");
                if(choiceSource==null||Int(choiceSource)==0)choiceSource=Get(network,"Source");
                object choiceSourceEntity=null;if(Int(choiceSource)>0)choiceSourceEntity=Call(game,"GetEntity",Int(choiceSource));
                bool sub=Yes(Call(choice,"HasSubOption"));
                var parent=Call(choice,"GetSubOptionParentCard");
                var choiceCards=new List<object>();int choiceIndex=0;
                foreach(var c in Each(Call(choice,"GetFriendlyCards"))) {
                    choiceIndex++;var data=Card(c,camera,height);if(data==null)continue;
                    data["choice_index"]=choiceIndex;data["choice_ready"]=TryCall(choice,"IsChoiceCardReady",c);
                    AddChoiceHitData(data,c,camera,height);
                    choiceCards.Add(data);
                }
                result["choice"]=new Dictionary<string,object>{
                    {"suboption",sub},{"parent",Card(parent,camera,height)},
                    {"instance",Call(state,"GetHashCode")},{"local_selected_ids",EntityIds(Get(state,"m_chosenEntities"))},
                    {"entity_ids",EntityIds(Get(network,"Entities")??Get(state,"m_entityIDs"))},
                    {"id",sub?0:Int(Get(network,"ID"))},{"source",choiceSource},{"source_card_id",Call(choiceSourceEntity,"GetCardId")},
                    {"shown",state!=null&&(sub||Yes(Get(state,"m_hasBeenRevealed")))&&!Yes(Get(state,"m_hasBeenConcealed"))&&!Yes(Get(state,"m_waitingToStart"))},
                    {"display",Convert.ToString(Get(state,"m_choiceDisplayType"))},
                    {"count_min",Get(network,"CountMin")},{"count_max",Get(network,"CountMax")},
                    {"cards",choiceCards},
                    {"selected",Cards(Call(game,"GetChosenEntities"),camera,height)},
                    {"confirm",Button(Get(choice,"m_confirmChoiceButton"),camera,height)}
                };
                if(Yes(((Dictionary<string,object>)result["choice"])["shown"]))result["input_diagnostics"]=InputDiagnostics();
                var gameMenu=Get(Find("GameMenu"),"s_instance");
                result["game_menu"]=new Dictionary<string,object>{{"concede",Button(Get(gameMenu,"m_concedeButton"),Get(Singleton("OverlayUI"),"m_UICamera")??camera,height)}};
                result["emotes"]=Emotes(camera,height,game);
                result["opponent_emotes"]=((Dictionary<string,object>)result["emotes"])["opponent"];
                result["rewind"]=Rewind(camera,height,game);
                result["assemble"]=Assemble(camera,height,game);
                result["starship_hud"]=StarshipHud(camera,height,choice);
                return Json(result);
            }catch(Exception error){return Json(new Dictionary<string,object>{{"error",error.GetBaseException().GetType().Name+":"+error.GetBaseException().Message},{"error_stack",error.GetBaseException().StackTrace},{"error_query",error.Data["query"]}});}
        }
        static string Json(object value) {
            if(value==null)return "null";
            if(value is string text){var b=new StringBuilder("\"");foreach(char c in text){if(c=='\"'||c=='\\')b.Append('\\').Append(c);else if(c<' ')b.Append("\\u").Append(((int)c).ToString("x4"));else b.Append(c);}return b.Append('"').ToString();}
            if(value is bool flag)return flag?"true":"false";
            if(value is IDictionary map){var entries=new List<string>();foreach(DictionaryEntry entry in map)entries.Add(Json(Convert.ToString(entry.Key))+":"+Json(entry.Value));return "{"+string.Join(",",entries)+"}";}
            if(value is IEnumerable list){var entries=new List<string>();foreach(var item in list)entries.Add(Json(item));return "["+string.Join(",",entries)+"]";}
            return Convert.ToString(value,CultureInfo.InvariantCulture);
        }
    }
}
