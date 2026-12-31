// Explicitly authorized session setup; never used for recommendation inputs.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Reflection;
using System.Text;

namespace EmberArk.UiRead {
    public static partial class SessionTools {
        static readonly BindingFlags F=BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.Instance|BindingFlags.Static;
        static Type Find(string n){return ReflectionMetadata.Find(n);}
        static object Call(object o,string n,params object[] args){
            if(o==null)return null;var t=o as Type??o.GetType();
            var method=ReflectionMetadata.Method(t,n,args);
            return method==null?null:method.Invoke(o is Type?null:o,args);
        }
        static object Get(object o,string n){
            if(o==null)return null;var target=o is Type?null:o;
            var member=ReflectionMetadata.Member(o as Type??o.GetType(),n);
            if(member is PropertyInfo property)return property.GetValue(target,null);
            return (member as FieldInfo)?.GetValue(target);
        }
        static object One(string n){return Call(Find(n),"Get");}
        static string Q(string s){return "\""+(s??"").Replace("\\","\\\\").Replace("\"","\\\"").Replace("\r","\\r").Replace("\n","\\n")+"\"";}
        public static string EnsureCasual(){return EnsureQueue("VFT_CASUAL",false,"ensure_casual");}
        public static string OpenMinionAbilities(string request){
            try{
                var parts=request.Split('|');int id,optionId;
                if(parts.Length!=4||!int.TryParse(parts[0],out id)||id<=0||!int.TryParse(parts[2],out optionId)||parts[3].Length==0)throw new ArgumentException("invalid_skill_menu_request");
                var result=new Dictionary<string,object>{{"operation","open_minion_abilities"},{"handled",false},{"source_id",parts[0]}};
                var game=One("GameState");var input=One("InputManager");var choices=One("ChoiceCardMgr");
                if(Convert.ToString(Call(One("SceneMgr"),"GetMode"))!="GAMEPLAY"||Convert.ToBoolean(Call(One("GameMgr"),"IsSpectator"))||
                   !Convert.ToBoolean(Call(game,"IsFriendlySidePlayerTurn"))||Convert.ToBoolean(Call(game,"IsGameOver"))||
                   Convert.ToBoolean(Call(game,"IsBusy"))||!Convert.ToBoolean(Call(input,"IsInputEnabled"))||!Convert.ToBoolean(Call(input,"PermitDecisionMakingInput")))return Json(result);
                // Once SUB_OPTION has begun, even before its cards appear, a
                // second source activation can cancel it. Never replay there.
                if(Convert.ToString(Call(game,"GetResponseMode"))!="OPTION"||Convert.ToBoolean(Call(choices,"HasSubOption"))||Convert.ToBoolean(Call(choices,"IsWaitingToShowSubOptions"))||Convert.ToBoolean(Call(choices,"IsFriendlyShown")))return Json(result);
                var options=Call(game,"GetOptionsPacket");
                if(Convert.ToInt32(Get(options,"ID"))!=optionId)return Json(result);
                var entity=Call(game,"GetEntity",id);
                if(entity==null||Convert.ToString(Call(entity,"GetCardId"))!=parts[1]||Convert.ToString(Call(entity,"GetZone"))!="PLAY"||
                   !Convert.ToBoolean(Call(entity,"IsControlledByLocalUser"))||!Convert.ToBoolean(Call(entity,"IsActivatableMinion"))||!Convert.ToBoolean(Call(entity,"HasActivatableMinionAbilities")))return Json(result);
                bool legal=false;
                foreach(var option in Get(options,"List") as IEnumerable??new object[0]){
                    var main=Get(option,"Main");
                    if(Convert.ToString(Get(main,"ID"))!=parts[0]||Convert.ToString(Get(Get(main,"PlayErrorInfo"),"PlayError"))!="NONE")continue;
                    foreach(var sub in Get(option,"Subs") as IEnumerable??new object[0])
                        if(Convert.ToString(Get(Get(sub,"PlayErrorInfo"),"PlayError"))=="NONE"&&
                           Convert.ToString(Call(Call(game,"GetEntity",Convert.ToInt32(Get(sub,"ID"))),"GetCardId"))==parts[3])legal=true;
                }
                if(!legal)return Json(result);
                var method=input.GetType().GetMethod("HandleClickOnCardInBattlefield",F,null,new[]{entity.GetType(),typeof(bool)},null);
                if(method==null)throw new MissingMethodException("HandleClickOnCardInBattlefield");
                // The client's normal click handler, with its own legality and
                // animation logic; no physical input or direct server message.
                method.Invoke(input,new object[]{entity,true});
                result["handled"]=true;result["response_mode"]=Convert.ToString(Call(game,"GetResponseMode"));
                result["menu_pending"]=Call(choices,"IsWaitingToShowSubOptions");return Json(result);
            }catch(Exception e){return "{\"error\":"+Q(e.GetBaseException().Message)+"}";}
        }
        public static string StartupScreen(){
            try{
                var result=new Dictionary<string,object>{{"operation","startup_screen"},{"scene",Convert.ToString(Call(One("SceneMgr"),"GetMode"))},{"ready",false}};
                if(Convert.ToString(result["scene"])!="LOGIN")return Json(result);
                var type=Find("RatingsPopupControl");var root=Call(Find("UnityEngine.Object"),"FindObjectOfType",type);
                if(root==null||!Convert.ToBoolean(Get(root,"WaitForUserToStart"))||!Convert.ToBoolean(Get(Get(root,"gameObject"),"activeInHierarchy")))return Json(result);
                int height=Convert.ToInt32(Get(Find("UnityEngine.Screen"),"height"));
                result["width"]=Get(Find("UnityEngine.Screen"),"width");result["height"]=height;result["instance"]=root.GetHashCode();
                var camera=Get(One("OverlayUI"),"m_UICamera");var controls=new List<object>();
                foreach(var collider in Call(root,"GetComponentsInChildren",Find("UnityEngine.Collider"),false) as IEnumerable??new object[0]){
                    if(!Convert.ToBoolean(Get(collider,"enabled"))||!Convert.ToBoolean(Get(Get(collider,"gameObject"),"activeInHierarchy")))continue;
                    controls.Add(new Dictionary<string,object>{{"name",Get(collider,"name")},{"point",UiHitPoint(collider,camera,height)}});
                }
                result["ready"]=true;result["controls"]=controls;return Json(result);
            }catch(Exception e){return "{\"error\":"+Q(e.GetBaseException().Message)+"}";}
        }
        public static string RefreshTestDeckPicker(string expectedId){
            try{
                if(Convert.ToString(Call(One("SceneMgr"),"GetMode"))!="TOURNAMENT"||Convert.ToBoolean(Call(One("GameMgr"),"IsFindingGame")))throw new InvalidOperationException("test_refresh_requires_idle_menu");
                if(Convert.ToBoolean(Call(Find("Options"),"GetInRankedPlayMode")))throw new InvalidOperationException("test_refresh_requires_casual");
                long id;if(!long.TryParse(expectedId,out id)||id<=0)throw new InvalidOperationException("invalid_test_deck_id");
                var cm=One("CollectionManager");var deck=Call(cm,"GetBaseDeck",id);
                if(!Convert.ToString(Get(deck,"Name")).StartsWith("烬舟机制验证-")||Convert.ToInt32(Call(deck,"GetTotalCardCount"))!=30)throw new InvalidOperationException("test_deck_not_confirmed");
                // Mixed-era test cards require a Wild-format deck, while the
                // queue remains Casual. Save only this approved test deck.
                if(Convert.ToString(Get(deck,"FormatType"))!="FT_WILD"){
                    foreach(var item in Call(cm,"GetDecks") as IEnumerable??new object[0]){
                        var editable=Get(item,"Value");
                        if(Convert.ToInt64(Get(editable,"ID"))!=id)continue;
                        if(Object.ReferenceEquals(editable,deck))throw new InvalidOperationException("editable_deck_aliases_base");
                        var prop=editable.GetType().GetProperty("FormatType",F);
                        prop.SetValue(editable,Enum.Parse(prop.PropertyType,"FT_WILD"),null);
                        var send=editable.GetType().GetMethod("SendChanges",F);
                        send.Invoke(editable,new[]{Enum.Parse(send.GetParameters()[0].ParameterType,"SaveCurrentDeck")});
                        return "{\"operation\":\"refresh_test_deck_picker\",\"refreshed\":false,\"format_submitted\":true}";
                    }
                    throw new InvalidOperationException("editable_test_deck_missing");
                }
                var picker=One("DeckPickerTrayDisplay");
                foreach(var method in cm.GetType().GetMethods(F)){
                    var ps=method.GetParameters();
                    if(method.Name!="GetDecks"||ps.Length!=1||!ps[0].ParameterType.IsEnum)continue;
                    var decks=method.Invoke(cm,new[]{Enum.Parse(ps[0].ParameterType,"NORMAL_DECK")});
                    Call(picker,"SetupDeckPages",decks);
                    return "{\"operation\":\"refresh_test_deck_picker\",\"refreshed\":true,\"deck_id\":"+id+"}";
                }
                throw new MissingMethodException("GetDecks(DeckType)");
            }catch(Exception e){return "{\"error\":"+Q(e.GetBaseException().Message)+"}";}
        }
        public static string EnsureWildRanked(){return EnsureQueue("VFT_WILD",true,"ensure_wild_ranked");}
        public static string EnsureStandardRanked(){return EnsureQueue("VFT_STANDARD",true,"ensure_standard_ranked");}
        static string EnsureQueue(string expectedVisuals,bool expectedRanked,string operation){
            try{
                var scene=Convert.ToString(Call(One("SceneMgr"),"GetMode"));var picker=One("DeckPickerTrayDisplay");
                var result=new Dictionary<string,object>{{"operation",operation},{"confirmed",false},{"scene",scene}};
                if(scene!="TOURNAMENT"||picker==null||Convert.ToBoolean(Call(One("GameMgr"),"IsFindingGame")))return Json(result);
                if(BlockLobbyInput(result))return Json(result);
                var options=Find("Options");var method=picker.GetType().GetMethod("SwitchFormatTypeAndRankedPlayMode",F);
                if(method==null)throw new MissingMethodException("SwitchFormatTypeAndRankedPlayMode");
                if(Convert.ToBoolean(Call(options,"GetInRankedPlayMode"))!=expectedRanked||Convert.ToString(Get(picker,"m_visualsFormatType"))!=expectedVisuals)
                    method.Invoke(picker,new[]{Enum.Parse(method.GetParameters()[0].ParameterType,expectedVisuals)});
                var ranked=Call(options,"GetInRankedPlayMode");string visuals=Convert.ToString(Get(picker,"m_visualsFormatType"));
                result["ranked"]=ranked;result["visuals"]=visuals;result["confirmed"]=ranked is bool value&&value==expectedRanked&&visuals==expectedVisuals;
                return Json(result);
            }catch(Exception e){return "{\"error\":"+Q(e.GetBaseException().Message)+"}";}
        }
        public static string CollectionCounts(string ids){
            try{
                var cm=One("CollectionManager");if(cm==null)throw new InvalidOperationException("collection_not_ready");
                var parts=new List<string>();foreach(var id in ids.Split(',')){
                    if(id.Length==0)continue;var n=Call(cm,"GetTotalOwnedCount",id);
                    parts.Add(Q(id)+":"+Convert.ToString(n??0,CultureInfo.InvariantCulture));
                }
                return "{\"operation\":\"collection_counts\",\"counts\":{"+string.Join(",",parts)+"}}";
            }catch(Exception e){return "{\"error\":"+Q(e.GetBaseException().Message)+"}";}
        }
        public static string EnterConstructed(){
            try {
                var scene=Convert.ToString(Call(One("SceneMgr"),"GetMode"));
                var result=new Dictionary<string,object>{{"operation","enter_constructed"},{"scene",scene},{"submitted",false}};
                if(scene!="HUB")return Json(result);
                if(BlockLobbyInput(result))return Json(result);
                if(TryRewardScroll(result))return Json(result);
                var hub=Call(One("SceneMgr"),"GetScene");var type=Find("Hub");
                if(type==null||hub==null||!type.IsInstanceOfType(hub))throw new InvalidOperationException("hub_scene_unavailable");
                var method=type.GetMethod("OnBoxButtonPressed",F);
                if(method==null)throw new MissingMethodException("hub_constructed_callback_missing");
                method.Invoke(hub,new object[]{Enum.Parse(method.GetParameters()[0].ParameterType,"TRADITIONAL"),false,null});
                result["submitted"]=true;return Json(result);
            }catch(Exception error){return "{\"error\":"+Q(error.GetBaseException().Message)+"}";}
        }
        public static string StartupState(){
            var result=new Dictionary<string,object>{{"operation","startup_state"}};
            try{
                var scene=Convert.ToString(Call(One("SceneMgr"),"GetMode"));
                if(String.IsNullOrEmpty(scene))throw new InvalidOperationException("startup_scene_unavailable");
                result["scene"]=scene;
                // Lobby readiness must not depend on rank/options/player state.
                if(scene=="GAMEPLAY"){
                    var type=Convert.ToString(Call(One("GameMgr"),"GetGameType"));
                    if(String.IsNullOrEmpty(type))throw new InvalidOperationException("startup_game_type_unavailable");
                    result["game_type"]=type;
                }
            }catch(Exception error){result["error"]=error.GetBaseException().Message;}
            return Json(result);
        }
        // A destroyed Unity object can still have a managed reference. Never
        // dereference its gameObject or try to clear the client's input flags.
        static bool DestroyedView(object view){
            var unity=Find("UnityEngine.Object");
            return view!=null && unity!=null && unity.IsInstanceOfType(view)
                && Call(unity,"op_Implicit",view) is bool alive && !alive;
        }
        static string DialogBlock(){
            var dialogs=One("DialogManager");
            var dialog=Get(dialogs,"m_currentDialog");
            if(dialog!=null && DestroyedView(dialog)){
                if(Get(One("UniversalInputManager"),"m_gameDialogActive") is bool locked && locked)
                    return dialog.GetType().Name=="SeasonEndDialog"?"stale_season_dialog":"stale_game_dialog";
            }else if(dialog!=null){
                return dialog.GetType().Name=="SeasonEndDialog"?"season_dialog":"dialog_active";
            }
            if(Get(dialogs,"m_loadingDialog") is bool loading && loading)return "dialog_loading";
            return null;
        }
        static bool BlockLobbyInput(Dictionary<string,object> result){
            var reason=DialogBlock();
            if(reason==null && Call(One("DialogManager"),"WaitingToShowSeasonEndDialog") is bool waiting && waiting)
                reason="season_dialog";
            if(reason==null)return false;
            result["input_block"]=reason;
            return true;
        }
        static object MulliganMarks(object manager){
            var cards=Call(manager,"GetStartingCards") as IList;
            var flags=Get(manager,"m_handCardsMarkedForReplace") as bool[];
            if(cards==null || flags==null || cards.Count<3 || cards.Count>5)return null;
            var marks=new Dictionary<string,object>();
            for(int i=0;i<cards.Count;i++){
                var entity=Call(cards[i],"GetEntity");
                if(Convert.ToString(Call(entity,"GetCardId"))=="GAME_005")continue;
                string id=Convert.ToString(Call(entity,"GetEntityId"));
                if(String.IsNullOrEmpty(id)||marks.ContainsKey(id)||i>=flags.Length)return null;
                marks.Add(id,flags[i]);
            }
            return marks;
        }
        public static string GameInfo(){
            var game=One("GameMgr");var scene=Convert.ToString(Call(One("SceneMgr"),"GetMode"));
            object local=null,mulligan=null;
            if(scene=="GAMEPLAY")try{local=Call(One("GameState"),"GetFriendlyPlayerId");mulligan=Call(One("MulliganManager"),"IsMulliganActive");}catch{}
            var result=new Dictionary<string,object>{{"operation","game_info"},{"game_type",Convert.ToString(Call(game,"GetGameType"))},{"scene",scene},
                {"format",Convert.ToString(Call(Find("Options"),"GetFormatType"))},{"ranked_setting",Convert.ToBoolean(Call(Find("Options"),"GetInRankedPlayMode"))},
                {"finding_game",Convert.ToBoolean(Call(game,"IsFindingGame"))},{"find_game_state",Convert.ToString(Call(game,"GetFindGameState"))},
                {"local_player_id",local},{"mulligan_active",mulligan}};
            if(scene=="GAMEPLAY"){
                result["input_block"]=DialogBlock();
                if(mulligan is bool active && active && result["input_block"]==null)
                    result["mulligan_marks"]=MulliganMarks(One("MulliganManager"));
            }else if(scene=="TOURNAMENT"||scene=="HUB")BlockLobbyInput(result);
            return Json(result);
        }
        public static string StartCasual(string deck){return StartQueue(deck,"VFT_CASUAL",false,"start_casual");}
        public static string StartWildRanked(string deck){return StartQueue(deck,"VFT_WILD",true,"start_wild_ranked");}
        public static string StartStandardRanked(string deck){return StartQueue(deck,"VFT_STANDARD",true,"start_standard_ranked");}
        static string StartQueue(string expectedDeck,string expectedVisuals,bool expectedRanked,string operation){
            try{
                var picker=One("DeckPickerTrayDisplay");var game=One("GameMgr");var scene=Convert.ToString(Call(One("SceneMgr"),"GetMode"));
                var result=new Dictionary<string,object>{{"operation",operation},{"handled",false},{"scene",scene}};
                if(scene!="TOURNAMENT"||picker==null||Convert.ToBoolean(Call(game,"IsFindingGame")))return Json(result);
                if(BlockLobbyInput(result))return Json(result);
                if(!(Call(Find("Options"),"GetInRankedPlayMode") is bool ranked)||ranked!=expectedRanked||Convert.ToString(Get(picker,"m_visualsFormatType"))!=expectedVisuals)return Json(result);
                if(Convert.ToString(Call(picker,"GetSelectedDeckID"))!=expectedDeck||!Convert.ToBoolean(Call(Get(picker,"m_playButton"),"IsEnabled")))return Json(result);
                Call(picker,"OnPlayGameButtonReleased",(object)null);result["handled"]=true;result["finding_game"]=Call(game,"IsFindingGame");return Json(result);
            }catch(Exception e){return "{\"error\":"+Q(e.GetBaseException().Message)+"}";}
        }
        public static string ResultDialogStatus(){
            try{
                var result=new Dictionary<string,object>{{"operation","result_dialog_status"},{"scene",Convert.ToString(Call(One("SceneMgr"),"GetMode"))},
                    {"game_over",Convert.ToBoolean(Call(One("GameState"),"IsGameOver"))},{"handled",false},{"dialog_read_only",true}};
                result["dialog_present"]=TryResultDialog(result);return Json(result);
            }catch(Exception e){return "{\"error\":"+Q(e.GetBaseException().Message)+"}";}
        }
        public static string ContinueEndGame(){
            try{
                var game=One("GameState");var manager=One("GameMgr");var scene=Convert.ToString(Call(One("SceneMgr"),"GetMode"));
                bool over=Convert.ToBoolean(Call(game,"IsGameOver"));
                var result=new Dictionary<string,object>{{"operation","continue_end_game"},{"scene",scene},{"game_over",over},{"handled",false}};
                if(TryResultDialog(result)||TryRewardScroll(result)){
                    continueSince=cardBackReadyAt=0;
                    return Json(result);
                }
                bool solo=Call(manager,"IsBattlegroundSoloGame") is bool single&&single;
                if(scene!="GAMEPLAY"||Convert.ToBoolean(Call(manager,"IsSpectator"))||(!solo&&Convert.ToString(Call(manager,"GetGameType"))!="GT_CASUAL"&&Convert.ToString(Call(manager,"GetGameType"))!="GT_RANKED")){
                    continueSince=cardBackReadyAt=0;
                    return Json(result);
                }
                var screen=Get(Find("EndGameScreen"),"s_instance");var hitbox=Get(screen,"m_hitbox");
                var collider=Call(hitbox,"GetComponent",Find("UnityEngine.Collider"));
                bool ready=screen!=null&&Convert.ToBoolean(Get(Get(screen,"gameObject"),"activeInHierarchy"))&&Convert.ToBoolean(Get(Get(hitbox,"gameObject"),"activeInHierarchy"))&&Convert.ToBoolean(Get(collider,"enabled"))&&!Convert.ToBoolean(Call(screen,"IsPlayingBlockingAnim"));
                if(Get(screen,"m_inputBlocker") is int blockers && blockers>0)ready=false;
                result["ready"]=ready;
                var panels=new Dictionary<string,object>();
                foreach(var field in new[]{"m_shown","m_haveShownTwoScoop","m_isShowingRankChange","m_isShowingRankedReward","m_isShowingRankedCardBackProgress","m_isShowingTrackRewards","m_isShowingFixedRewards","m_isShowingPetRewards","m_isShowingProgressionQuestRewards","m_showingNextCompletedQuest","m_doneDisplayingRewards","m_inputBlocker","m_playingBlockingAnim"})panels[field]=Get(screen,field);
                var reward=Get(screen,"m_currentlyShowingReward");panels["reward_type"]=reward==null?null:reward.GetType().FullName;
                panels["reward_instance"]=reward==null?null:(object)reward.GetHashCode();
                result["screen_instance"]=screen==null?null:(object)screen.GetHashCode();
                result["panels"]=panels;
                if(panels["m_isShowingRankedCardBackProgress"] is bool cardBack && cardBack){
                    continueSince=0;
                    ContinueCardBack(screen,result,ready && over && !solo && Convert.ToString(Call(manager,"GetGameType"))=="GT_RANKED");
                    return Json(result);
                }
                if(ready){
                    result["game_over"]=true;result["stage"]="end_game";result["click_required"]=reward==null;
                    if(reward!=null)result["reward_wait_reason"]="reward_continue_unverified";
                    if(over && !solo && Call(manager,"IsSpectator") is bool watching && !watching)
                        CheckContinuePrompt(screen,hitbox,reward,panels,result);
                    else continueSince=0;
                    if(!(bool)result["click_required"])return Json(result);
                    int height=Convert.ToInt32(Get(Find("UnityEngine.Screen"),"height"));
                    result["width"]=Get(Find("UnityEngine.Screen"),"width");result["height"]=height;
                    result["continue_point"]=UiHitPoint(hitbox,Get(Find("UnityEngine.Camera"),"main"),height);
                }
                else continueSince=0;
                return Json(result);
            }catch(Exception e){return "{\"error\":"+Q(e.GetBaseException().Message)+"}";}
        }
        // Only the shared end-game "click to continue" surface is eligible.
        // Never advance the parent directly: a child may own the current release.
        static WeakReference continueScreen,continueListener,continueReward;
        static string continuePage;
        static long continueSince,continueLastSeen;
        static bool continueSent;
        static bool Active(object view)=>Get(Get(view,"gameObject"),"activeInHierarchy") is bool active && active;
        // These rewards have no input of their own. The result screen's
        // existing continue listener dismisses them and advances the queue.
        static bool PassiveReward(object reward){
            var baseType=Find("Reward");
            if(baseType==null || !baseType.IsInstanceOfType(reward) || !Active(reward)
                || !(Get(reward,"IsShown") is bool shown && shown)
                || !(Get(reward,"m_ready") is bool ready && ready))return false;
            var type=Get(Get(reward,"Data"),"RewardType") as Enum;
            if(type==null || !Enum.IsDefined(type.GetType(),type) || type.ToString()=="NONE" || type.ToString()=="REWARD_LIST")return false;
            var catcher=Get(reward,"m_clickCatcher");
            return (ExplicitlyNull(reward,"m_clickCatcher") || InactiveButton(catcher))
                && Get(reward,"m_clickListeners") is IList clicks && clicks.Count==0
                && Get(reward,"m_hideListeners") is IList hides && hides.Count==0
                && reward.GetType().GetMethod("Hide",F,null,new[]{typeof(bool)},null)?.DeclaringType==baseType;
        }
        static void CheckContinuePrompt(object screen,object hitbox,object reward,Dictionary<string,object> panels,Dictionary<string,object> result){
            long now=System.Diagnostics.Stopwatch.GetTimestamp(),hz=System.Diagnostics.Stopwatch.Frequency;
            long since=continueSince;
            continueSince=0;
            if(!(panels["m_shown"] is bool shown && shown) || !(panels["m_inputBlocker"] is int blockers && blockers==0)
                || !(panels["m_playingBlockingAnim"] is bool anim && !anim)
                || !Active(Get(screen,"m_continueText")) || hitbox.GetType().FullName!="PegUIElement")return;
            var eventType=Find("UIEventType");
            if(eventType==null || !eventType.IsEnum || !Enum.IsDefined(eventType,"RELEASE"))return;
            var release=Enum.Parse(eventType,"RELEASE");
            object[] args={release,null};
            if(!(Call(hitbox,"IsEnabled") is bool enabled && enabled)
                || !(Call(hitbox,"IsEnabled",release) is bool allowed && allowed)
                || !(Call(Get(hitbox,"m_eventListeners"),"TryGetValue",args) is bool found && found)
                || !(args[1] is IList listeners) || listeners.Count<1 || listeners.Count>2)return;
            // Victory/defeat may keep its own listener behind the child.
            // Dispatch only to the uniquely owned child, never to both.
            Delegate parent=null,child=null;
            foreach(var item in listeners){
                if(!(item is Delegate candidate) || candidate.GetInvocationList().Length!=1)return;
                if(ReferenceEquals(candidate.Target,screen)){
                    if(parent!=null || candidate.Method.Name!="ContinueButtonPress_PrevMode")return;
                    parent=candidate;
                }else{
                    if(child!=null || candidate.Method.Name!="OnClick" || !Active(candidate.Target)
                        || !(Get(candidate.Target,"m_closedCallback") is Action closed && closed.GetInvocationList().Length==1
                            && ReferenceEquals(closed.Target,screen)))return;
                    child=candidate;
                }
            }
            if(reward!=null){
                if(child!=null || parent==null || !PassiveReward(reward))return;
                if(!(panels["m_haveShownTwoScoop"] is bool displayed && displayed))return;
            }
            if(child==null){
                foreach(var field in panels)
                    if((field.Key.StartsWith("m_isShowing",StringComparison.Ordinal)||field.Key=="m_showingNextCompletedQuest")
                        && field.Value is bool visible && visible)return;
            }
            var listener=child??parent;
            var evt=Find("UIEvent");
            var constructor=evt?.GetConstructor(new[]{eventType,hitbox.GetType()});
            var parameters=listener.Method.GetParameters();
            if(constructor==null || listener.Method.ReturnType!=typeof(void) || parameters.Length!=1
                || parameters[0].ParameterType!=evt || !(Call(hitbox,"IsScrolling") is bool scrolling && !scrolling))return;
            string page=Json(panels);
            if(!ReferenceEquals(continueScreen?.Target,screen)||!ReferenceEquals(continueListener?.Target,listener)
                || !ReferenceEquals(continueReward?.Target,reward)||continuePage!=page){
                continueScreen=new WeakReference(screen);
                continueListener=new WeakReference(listener);
                continueReward=reward==null?null:new WeakReference(reward);
                continuePage=page;
                since=0;continueSent=false;
            }
            result["continue_owner"]=listener.Target.GetType().Name;
            if(reward!=null){
                result.Remove("reward_wait_reason");
                result["passive_reward"]=true;
            }
            if(continueSent){
                result["click_required"]=false;result["continue_release_pending"]=true;
                return;
            }
            // Normal isolated clicks get the first opportunity. A single slow
            // snapshot, a modal interruption or a new listener restarts the wait.
            continueSince=since==0 || now-continueLastSeen>3*hz ? now : since;
            continueLastSeen=now;
            if(now-continueSince<(reward==null?5:2)*hz)return;
            continueSent=true;result["click_required"]=false;
            listener.DynamicInvoke(constructor.Invoke(new[]{release,hitbox}));
            result["continue_release_submitted"]=true;result["handled"]=true;
        }
        // The seasonal progress view owns the release listener. It must finish
        // its own closing animation before the parent can display more rewards.
        static WeakReference cardBackView;
        static long cardBackReadyAt;
        static bool cardBackSubmitted;
        static void ContinueCardBack(object screen,Dictionary<string,object> result,bool eligible){
            result["stage"]="ranked_card_back_progress";
            result["click_required"]=false;
            result["ready"]=false;
            var view=Get(screen,"m_rankedCardBackProgress");
            if(view==null||view.GetType().FullName!="RankedCardBackProgressDisplay")return;
            if(!ReferenceEquals(cardBackView?.Target,view)){
                cardBackView=new WeakReference(view);
                cardBackReadyAt=0;
                cardBackSubmitted=false;
            }
            if(cardBackSubmitted){result["card_back_close_pending"]=true;return;}
            var fsm=Get(view,"m_fsm");
            result["card_back_state"]=Get(fsm,"ActiveStateName");
            if(!eligible || !(Get(screen,"m_shown") is bool shown && shown)
                || !(Get(view,"m_isDebugShow") is bool debug && !debug)
                || !(Get(view,"m_closedCallback") is Action closed && ReferenceEquals(closed.Target,screen))
                || !(Get(Get(view,"gameObject"),"activeInHierarchy") is bool active && active)
                || !(Get(view,"IsReady") is bool ready && ready)
                || !(Get(fsm,"enabled") is bool enabled && enabled)
                || String.IsNullOrEmpty(Convert.ToString(result["card_back_state"]))){
                cardBackReadyAt=0;
                return;
            }
            // Let the entrance and progress animation settle. Never spend the
            // one release during the initial animation or reset it on a poll.
            long now=System.Diagnostics.Stopwatch.GetTimestamp();
            if(cardBackReadyAt==0){cardBackReadyAt=now;return;}
            if(now-cardBackReadyAt<2*System.Diagnostics.Stopwatch.Frequency)return;
            var handler=ReflectionMetadata.Method(view.GetType(),"OnClick",new object[]{null});
            if(handler==null||handler.IsStatic||handler.ReturnType!=typeof(void)
                ||handler.GetParameters()[0].ParameterType.Name!="UIEvent"){
                result["card_back_wait_reason"]="close_handler_unavailable";
                return;
            }
            cardBackSubmitted=true;
            handler.Invoke(view,new object[]{null});
            result["handled"]=true;
            result["card_back_close_submitted"]=true;
        }
        static object confirmedResultDialog,confirmedResultInfo;
        static bool ExplicitlyNull(object source,string name){
            return source!=null && ReflectionMetadata.Member(source.GetType(),name) is FieldInfo field && field.GetValue(source)==null;
        }
        static bool InactiveButton(object button)=>Get(Get(button,"gameObject"),"activeInHierarchy") is bool active && !active;
        static bool PassiveNotice(object dialog,object info){
            // Missing fields must not be interpreted as missing callbacks.
            return dialog.GetType().FullName=="AlertPopup" && info?.GetType().FullName=="AlertPopup+PopupInfo"
                && Call(dialog,"IsShown") is bool shown && shown
                && Convert.ToString(Get(dialog,"m_showAnimState"))=="FINISHED"
                && Get(dialog,"m_wasPressed") is bool pressed && !pressed
                && ExplicitlyNull(dialog,"m_updateInfo") && ExplicitlyNull(info,"m_responseCallback")
                && ExplicitlyNull(info,"m_responseUserData") && ExplicitlyNull(info,"m_okText")
                && Get(dialog,"m_hideListeners") is IList hiding && hiding.Count==0
                && Get(dialog,"m_hiddenOrDestroyedListeners") is IList hidden && hidden.Count==0
                && InactiveButton(Get(dialog,"m_confirmButton")) && InactiveButton(Get(dialog,"m_cancelButton"));
        }
        static bool TryResultDialog(Dictionary<string,object> result){
            var dialogs=One("DialogManager");
            var dialog=Get(dialogs,"m_currentDialog");
            if(DestroyedView(dialog)){
                if(Get(One("UniversalInputManager"),"m_gameDialogActive") is bool locked && locked){
                    result["stage"]="stale_game_dialog";result["dialog_type"]=dialog.GetType().Name;
                    result["ready"]=false;result["click_required"]=false;
                    return true;
                }
                dialog=null;
            }
            if(!Active(dialog)){
                // Requests can remain queued until the result screen closes.
                // Only an actual load or an outgoing view blocks its parent.
                if(result.ContainsKey("dialog_read_only") || Convert.ToString(result["scene"])!="GAMEPLAY"
                    || (dialog==null && !(Get(dialogs,"m_loadingDialog") is bool loading && loading)))return false;
                result["stage"]="dialog_transition";result["ready"]=false;result["click_required"]=false;
                return true;
            }
            result["stage"]="blocking_dialog";result["ready"]=false;result["click_required"]=false;
            var info=Call(dialog,"GetInfo");string text=Convert.ToString(Get(info,"m_text"));
            result["dialog_type"]=dialog.GetType().Name;result["dialog_text"]=text;result["dialog_id"]=Get(info,"m_id");
            result["screen_instance"]=dialog.GetHashCode();
            if(result.ContainsKey("dialog_read_only"))return true;
            if(dialog.GetType().FullName=="AlertPopup" && (Get(dialog,"m_wasPressed") is bool pressed && pressed
                || Convert.ToString(Get(dialog,"m_showAnimState"))=="IN_PROGRESS" || Get(dialog,"m_updateInfo")!=null)){
                result["stage"]="dialog_transition";
                return true;
            }
            // Recognized opponent error, or a default OK with no action attached.
            string normalized=text.Replace(" ","").Replace("\r","").Replace("\n","").Replace("\t","");
            bool known=normalized.Contains("由于你的对手无法连接")&&normalized.Contains("游戏无法继续");
            var manager=One("GameMgr");string type=Convert.ToString(Call(manager,"GetGameType"));
            var button=Get(dialog,"m_okayButton");
            if(dialog.GetType().Name!="AlertPopup"||!Convert.ToBoolean(result["game_over"])||
               Convert.ToString(result["scene"])!="GAMEPLAY"||Convert.ToBoolean(Call(manager,"IsSpectator"))||
               (type!="GT_CASUAL"&&type!="GT_RANKED"&&!Convert.ToBoolean(Call(manager,"IsBattlegroundSoloGame")))||
               Convert.ToString(Get(info,"m_responseDisplay"))!="OK"||
               !Convert.ToBoolean(Get(Get(button,"gameObject"),"activeInHierarchy"))||!Convert.ToBoolean(Get(button,"enabled")))return true;
            if(!known){
                var screen=Get(Find("EndGameScreen"),"s_instance");
                if((type!="GT_CASUAL"&&type!="GT_RANKED") || !(Call(manager,"IsSpectator") is bool watching && !watching)
                    || !Active(screen) || !(Get(screen,"m_shown") is bool shown && shown) || !PassiveNotice(dialog,info))return true;
            }
            result["stage"]=known?"opponent_unavailable_dialog":"passive_result_notice";
            if(ReferenceEquals(dialog,confirmedResultDialog)&&ReferenceEquals(info,confirmedResultInfo)){
                result["dialog_confirmation_pending"]=true;return true;
            }
            var method=dialog.GetType().GetMethod("ButtonPress",F);
            if(method==null||method.GetParameters().Length!=1)return true;
            var response=Enum.Parse(method.GetParameters()[0].ParameterType,"OK");
            confirmedResultDialog=dialog;confirmedResultInfo=info;
            method.Invoke(dialog,new[]{response});
            result["handled"]=true;result["dialog_confirm_submitted"]=true;return true;
        }
        // RewardPresenter disables EndGameScreen.m_hitbox while its own scroll
        // is shown. Use the scroll's normal close handler: it acknowledges the
        // reward, invokes its listeners and restores the parent hitbox.
        // Never call the parent's ContinueEvents or choose/equip a reward.
        static long rewardCloseSequence;
        static object lastRewardSubmission;
        static DateTime nextRewardSubmission;
        static bool TryRewardScroll(Dictionary<string,object> result){
            string scene=Convert.ToString(result["scene"]);
            if(scene!="GAMEPLAY"&&scene!="HUB"&&scene!="TOURNAMENT")return false;
            if(Convert.ToBoolean(Call(One("GameMgr"),"IsSpectator")))return false;
            if(scene=="GAMEPLAY"){
                var end=Get(Find("EndGameScreen"),"s_instance");
                // Quest/fixed rewards do not necessarily set the track flag.
                // Still require the post-game screen, never a live match.
                if(!Convert.ToBoolean(Get(end,"m_shown")))return false;
            }
            var presenter=Call(One("Hearthstone.Progression.RewardTrackManager"),"GetRewardPresenter");
            bool shown=Call(presenter,"IsShowingReward") is bool showing&&showing;
            var type=Find("Hearthstone.Progression.RewardScroll");if(type==null)return false;
            var active=new List<object>();
            foreach(var scroll in Call(Find("UnityEngine.Object"),"FindObjectsOfType",type) as IEnumerable??new object[0])
                if(Convert.ToBoolean(Get(Get(scroll,"gameObject"),"activeInHierarchy")))active.Add(scroll);
            // A hidden callback may synchronously show the next scroll before
            // the outgoing presenter callback clears its showing flag. The
            // visible, ready scroll is authoritative even when that flag lags.
            if(!shown&&active.Count==0)return false;
            result["stage"]="reward_scroll";
            result["ready"]=false;result["reward_pending"]=true;
            result["reward_close_sequence"]=rewardCloseSequence;
            result["active_reward_count"]=active.Count;
            result["reward_presenter_showing"]=shown;
            if(active.Count==0){result["reward_wait_reason"]="reward_view_pending";return true;}
            // The outgoing scroll may remain active during the next one's
            // entrance animation. Only one ready, stable candidate may close.
            var candidates=new List<object>();
            foreach(var scroll in active){
                var view=Get(scroll,"m_widget");
                if(Get(view,"IsReady") is bool ready&&ready&&!Convert.ToBoolean(Get(view,"IsChangingStates")))candidates.Add(scroll);
            }
            if(candidates.Count!=1){result["reward_wait_reason"]="reward_animation_or_ambiguous";return true;}
            var reward=candidates[0];var widget=Get(reward,"m_widget");
            result["screen_instance"]=reward.GetHashCode();
            object model=null;
            foreach(var method in widget.GetType().GetMethods(F)){
                var ps=method.GetParameters();
                if(method.Name!="GetDataModel"||ps.Length!=2||ps[0].ParameterType!=typeof(int)||!ps[1].IsOut)continue;
                var args=new object[]{257,null};if(method.Invoke(widget,args) is bool found&&found)model=args[1];break;
            }
            var list=Get(model,"RewardList");
            // Unknown schemas and ChooseOne rewards require explicit handling.
            if(list==null||!(Get(list,"ChooseOne") is bool choose)){result["reward_wait_reason"]="reward_schema_unavailable";return true;}
            if(choose){result["reward_wait_reason"]="manual_reward_choice_required";return true;}
            if(reward.GetType().GetMethod("Hide",F,null,new[]{typeof(bool)},null)==null){result["reward_wait_reason"]="reward_close_handler_unavailable";return true;}
            result["ready"]=true;
            if(ReferenceEquals(lastRewardSubmission,reward)&&DateTime.UtcNow<nextRewardSubmission){
                result["reward_wait_reason"]="awaiting_reward_close";return true;
            }
            lastRewardSubmission=reward;nextRewardSubmission=DateTime.UtcNow.AddSeconds(1);
            Call(reward,"Hide",false);
            result["ready"]=true;result["handled"]=true;
            // A close acknowledges one page, not the whole reward queue.
            result["reward_close_sequence"]=++rewardCloseSequence;
            result["reward_close_confirmed"]=!Convert.ToBoolean(Get(Get(reward,"gameObject"),"activeInHierarchy"))
                ||Convert.ToBoolean(Get(widget,"IsChangingStates"))
                ||(Call(presenter,"IsShowingReward") is bool stillShown&&!stillShown);
            result["reward_close_submitted"]=true;
            return true;
        }
        static string Json(object value){
            if(value==null)return "null";
            if(value is string text)return Q(text);
            if(value is bool flag)return flag?"true":"false";
            if(value is IDictionary map){var items=new List<string>();foreach(DictionaryEntry e in map)items.Add(Q(Convert.ToString(e.Key))+":"+Json(e.Value));return "{"+string.Join(",",items)+"}";}
            if(value is IEnumerable list){var items=new List<string>();foreach(var item in list)items.Add(Json(item));return "["+string.Join(",",items)+"]";}
            return Convert.ToString(value,CultureInfo.InvariantCulture);
        }
        static object UiPoint(object component,object camera,int height){
            if(component==null||camera==null)return null;
            var pos=Get(Get(component,"transform"),"position");if(pos==null)return null;
            var p=Call(camera,"WorldToScreenPoint",pos);
            return new Dictionary<string,object>{{"x",Get(p,"x")},{"y",height-Convert.ToSingle(Get(p,"y"))},{"z",Get(p,"z")}};
        }
        static object UiHitPoint(object component,object camera,int height){
            var collider=Call(component,"GetComponent",Find("UnityEngine.Collider"));
            if(collider==null||camera==null||!Convert.ToBoolean(Get(collider,"enabled")))return null;
            var center=Get(Get(collider,"bounds"),"center");if(center==null)return null;
            var point=Call(camera,"WorldToScreenPoint",center);
            return new Dictionary<string,object>{{"x",Get(point,"x")},{"y",height-Convert.ToSingle(Get(point,"y"))},{"z",Get(point,"z")}};
        }
        // Read actual picker ordering and selected ID; no deck selection or inputs.
        public static string DeckPicker(){
            try{
                var picker=One("DeckPickerTrayDisplay");string scene=Convert.ToString(Call(One("SceneMgr"),"GetMode"));
                var result=new Dictionary<string,object>{{"operation","deck_picker"},{"scene",scene},{"ready",picker!=null&&scene=="TOURNAMENT"}};
                if(picker==null||scene!="TOURNAMENT")return Json(result);
                int width=Convert.ToInt32(Get(Find("UnityEngine.Screen"),"width")),height=Convert.ToInt32(Get(Find("UnityEngine.Screen"),"height"));
                var camera=Get(Find("UnityEngine.Camera"),"main");
                result["width"]=width;result["height"]=height;result["current_page"]=Get(picker,"m_currentPageIndex");
                result["selected_id"]=Convert.ToString(Call(picker,"GetSelectedDeckID"));
                result["ranked"]=Call(Find("Options"),"GetInRankedPlayMode");
                result["visuals"]=Convert.ToString(Get(picker,"m_visualsFormatType"));
                var decks=new List<object>();int page=0;
                foreach(var p in Get(picker,"m_customPages") as IEnumerable??new object[0]){
                    int slot=0;foreach(var box in Get(p,"m_customDecks") as IEnumerable??new object[0]){
                        var deck=Call(box,"GetCollectionDeck");long id=Convert.ToInt64(Call(box,"GetDeckID")??0);
                        if(id>0)decks.Add(new Dictionary<string,object>{{"deck_id",id.ToString()},{"name",Get(deck,"Name")},{"page",page},{"slot",slot},{"active",Get(Get(box,"gameObject"),"activeInHierarchy")},{"selectable",Call(box,"CanSelectDeck")},{"point",UiPoint(box,camera,height)}});
                        slot++;
                    }page++;
                }
                result["decks"]=decks;result["page_count"]=page;
                result["previous"]=UiHitPoint(Get(picker,"m_leftArrow"),camera,height);
                result["next"]=UiHitPoint(Get(picker,"m_rightArrow"),camera,height);
                var play=Get(picker,"m_playButton");
                result["play"]=new Dictionary<string,object>{{"enabled",Call(play,"IsEnabled")},{"point",UiHitPoint(play,camera,height)}};
                return Json(result);
            }catch(Exception e){return "{\"error\":"+Q(e.GetBaseException().Message)+"}";}
        }
        static string requestedName=null;
        static string replacementSpec=null;
        static string ReplacementResult(string state,long id){return "{\"operation\":\"replace_test_deck\",\"state\":"+Q(state)+",\"deck_id\":"+id+"}";}
        public static string ReplaceTestDeck(string spec){
            try{
                var parts=spec.Split('\n');
                if(parts.Length!=4||!parts[1].StartsWith("烬舟验证星舰")||parts[1].Length>24||parts[2]!="HERO_07")throw new InvalidOperationException("unapproved_test_deck_replacement");
                long id=long.Parse(parts[0]);var cards=parts[3].Split(',');if(id<=0||cards.Length!=30)throw new InvalidOperationException("invalid_test_deck_spec");
                if(replacementSpec!=null&&replacementSpec!=spec)throw new InvalidOperationException("another_replacement_exists");
                if(Convert.ToString(Call(One("SceneMgr"),"GetMode"))!="TOURNAMENT")return ReplacementResult("waiting_for_menu",id);
                if(!(Call(Find("Options"),"GetInRankedPlayMode") is bool ranked)||ranked)throw new InvalidOperationException("replacement_requires_casual");
                var cm=One("CollectionManager");var deck=Call(cm,"GetDeck",id);var baseDeck=Call(cm,"GetBaseDeck",id);
                if(deck==null||baseDeck==null||Convert.ToString(Get(deck,"Name"))!=parts[1]||Convert.ToString(Get(baseDeck,"Name"))!=parts[1])throw new InvalidOperationException("test_deck_identity_mismatch");
                var wanted=new Dictionary<string,int>();foreach(var c in cards){if(!wanted.ContainsKey(c))wanted[c]=0;wanted[c]++;}
                foreach(var e in wanted){
                    if(e.Value>2||Convert.ToInt32(Call(cm,"GetTotalOwnedCount",e.Key))<e.Value)throw new InvalidOperationException("card_not_owned:"+e.Key);
                    var def=Call(One("DefLoader"),"GetEntityDef",e.Key);string cls=Convert.ToString(Call(def,"GetClass"));
                    if(cls!="WARLOCK"&&cls!="NEUTRAL")throw new InvalidOperationException("card_class_invalid");
                    if(Convert.ToString(Call(def,"GetRarity"))=="LEGENDARY"&&e.Value>1)throw new InvalidOperationException("legendary_duplicate");
                }
                if(replacementSpec==null){
                    if(Object.ReferenceEquals(deck,baseDeck))throw new InvalidOperationException("editable_deck_aliases_base");
                    try{
                        Call(deck,"RemoveAllCards");
                        var premiumMethod=deck.GetType().GetMethod("GetPreferredPremiumThatCanBeAdded",F);var add=deck.GetType().GetMethod("AddCard",F);var ap=add.GetParameters();
                        foreach(var cardId in cards){
                            object[] pa={cardId,0};var premium=premiumMethod.Invoke(deck,pa);
                            if(premium==null||!Convert.ToBoolean(Call(deck,"CanCardBeAddedAsOwned",cardId,premium,pa[1])))throw new InvalidOperationException("owned_card_rejected:"+cardId);
                            if(!Convert.ToBoolean(add.Invoke(deck,new object[]{cardId,premium,pa[1],false,null,Array.CreateInstance(ap[5].ParameterType.GetElementType(),0)})))throw new InvalidOperationException("card_rejected:"+cardId);
                        }
                    }catch{Call(deck,"CopyContents",baseDeck);throw;}
                    replacementSpec=spec;
                    var send=deck.GetType().GetMethod("SendChanges",F);send.Invoke(deck,new[]{Enum.Parse(send.GetParameters()[0].ParameterType,"SaveCurrentDeck")});
                    return ReplacementResult("contents_submitted",id);
                }
                var actual=new Dictionary<string,int>();foreach(var c in Call(baseDeck,"GetCardsWithCardID") as IEnumerable??new object[0]){string key=Convert.ToString(c);if(!actual.ContainsKey(key))actual[key]=0;actual[key]++;}
                bool same=actual.Count==wanted.Count;foreach(var e in wanted)if(!actual.ContainsKey(e.Key)||actual[e.Key]!=e.Value)same=false;
                return ReplacementResult(same?"server_contents_confirmed":"waiting_for_server_contents",id);
            }catch(Exception e){return "{\"error\":"+Q(e.GetBaseException().Message)+"}";}
        }
        static string requestedSpec=null;
        static long createdId=0;
        static bool saved=false;
        static string DeckResult(string state,long id=0){return "{\"operation\":\"create_test_deck\",\"state\":"+Q(state)+",\"deck_id\":"+id+"}";}
        public static string CreateTestDeck(string spec){
            try{
                var parts=spec.Split('\n');
                var classes=new Dictionary<string,string>{{"HERO_01","WARRIOR"},{"HERO_02","SHAMAN"},{"HERO_03","ROGUE"},{"HERO_04","PALADIN"},{"HERO_05","HUNTER"},{"HERO_06","DRUID"},{"HERO_07","WARLOCK"},{"HERO_08","MAGE"},{"HERO_09","PRIEST"},{"HERO_10","DEMONHUNTER"},{"HERO_11","DEATHKNIGHT"}};
                if(parts.Length!=3||parts[0].Length>24||!classes.ContainsKey(parts[1])||!(parts[0].StartsWith("烬舟机制验证-")||(parts[0].StartsWith("烬舟验证星舰")&&parts[1]=="HERO_07")))throw new InvalidOperationException("unapproved_test_deck_spec");
                string name=parts[0];var cards=parts[2].Split(',');if(cards.Length!=30)throw new InvalidOperationException("test_deck_must_have_30_cards");
                if(requestedSpec!=null&&requestedSpec!=spec)throw new InvalidOperationException("another_test_deck_request_exists");
                string scene=Convert.ToString(Call(One("SceneMgr"),"GetMode"));
                if(scene!="TOURNAMENT")return DeckResult("waiting_for_menu");
                if(Convert.ToBoolean(Call(Find("Options"),"GetInRankedPlayMode")))throw new InvalidOperationException("test_setup_requires_casual");
                var cm=One("CollectionManager");if(cm==null)throw new InvalidOperationException("collection_not_ready");
                var counts=new Dictionary<string,int>();foreach(var id in cards){if(!counts.ContainsKey(id))counts[id]=0;counts[id]++;}
                foreach(var entry in counts){
                    if(entry.Value>2||Convert.ToInt32(Call(cm,"GetTotalOwnedCount",entry.Key))<entry.Value)throw new InvalidOperationException("card_not_owned:"+entry.Key);
                    var def=Call(One("DefLoader"),"GetEntityDef",entry.Key);string cls=Convert.ToString(Call(def,"GetClass"));
                    if(cls!=classes[parts[1]]&&cls!="NEUTRAL")throw new InvalidOperationException("card_class_invalid:"+entry.Key);
                    if(Convert.ToString(Call(def,"GetRarity"))=="LEGENDARY"&&entry.Value>1)throw new InvalidOperationException("legendary_duplicate");
                }
                object deck=null;
                var decks=Call(cm,"GetDecks") as IEnumerable;
                if(decks!=null)foreach(var item in decks){var d=Get(item,"Value");if(Convert.ToString(Get(d,"Name"))==name){deck=d;break;}}
                if(requestedName==null){
                    if(deck!=null)throw new InvalidOperationException("test_deck_name_already_exists");
                    requestedName=name;requestedSpec=spec;
                    var method=cm.GetType().GetMethod("SendCreateDeck",F);var ps=method.GetParameters();
                    method.Invoke(cm,new object[]{Enum.Parse(ps[0].ParameterType,"NORMAL_DECK"),name,parts[1],Enum.Parse(ps[3].ParameterType,"DECK_SOURCE_TYPE_NORMAL"),null,false});
                    return DeckResult("creation_requested");
                }
                if(deck==null)return DeckResult("waiting_for_created_deck");
                long idValue=Convert.ToInt64(Get(deck,"ID"));if(createdId!=0&&idValue!=createdId)throw new InvalidOperationException("test_deck_identity_changed");createdId=idValue;
                if(!saved){
                    if(Convert.ToInt32(Call(deck,"GetTotalCardCount"))!=0)throw new InvalidOperationException("new_test_deck_not_empty");
                    if(Object.ReferenceEquals(deck,Call(cm,"GetBaseDeck",createdId)))throw new InvalidOperationException("editable_deck_aliases_base");
                    var premiumMethod=deck.GetType().GetMethod("GetPreferredPremiumThatCanBeAdded",F);
                    var add=deck.GetType().GetMethod("AddCard",F);var parameters=add.GetParameters();
                    foreach(var cardId in cards){
                        object[] premiumArgs={cardId,0};var premium=premiumMethod.Invoke(deck,premiumArgs);
                        if(premium==null)throw new InvalidOperationException("owned_premium_missing:"+cardId);
                        if(!Convert.ToBoolean(Call(deck,"CanCardBeAddedAsOwned",cardId,premium,premiumArgs[1])))throw new InvalidOperationException("cannot_add_as_owned:"+cardId);
                        bool ok=Convert.ToBoolean(add.Invoke(deck,new object[]{cardId,premium,premiumArgs[1],false,null,Array.CreateInstance(parameters[5].ParameterType.GetElementType(),0)}));
                        if(!ok)throw new InvalidOperationException("card_rejected:"+cardId);
                    }
                    if(Convert.ToInt32(Call(deck,"GetTotalCardCount"))!=30)throw new InvalidOperationException("filled_deck_count_wrong");
                    var send=deck.GetType().GetMethod("SendChanges",F);var enumType=send.GetParameters()[0].ParameterType;
                    var source=Enum.Parse(enumType,"SaveCurrentDeck");
                    send.Invoke(deck,new[]{source});saved=true;return DeckResult("contents_submitted",createdId);
                }
                var baseDeck=Call(cm,"GetBaseDeck",createdId);
                if(Convert.ToInt32(Call(baseDeck,"GetTotalCardCount"))==30)return DeckResult("server_contents_confirmed",createdId);
                return DeckResult("waiting_for_server_contents",createdId);
            }catch(Exception e){return "{\"error\":"+Q(e.GetBaseException().Message)+"}";}
        }
    }
}
