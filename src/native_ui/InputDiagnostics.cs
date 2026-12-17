using System;
using System.Collections.Generic;
namespace EmberArk.UiRead {
 public static partial class ReadOnlySnapshot {
  static object InputDiagnostics(){
   var input=Singleton("InputManager");var game=Singleton("GameState");var universal=Singleton("UniversalInputManager");
   var local=TryCall(game,"GetLocalSidePlayer");var friendly=TryCall(game,"GetFriendlySidePlayer");
   var data=new Dictionary<string,object>{{"permitted",TryCall(input,"PermitDecisionMakingInput")},{"response",Convert.ToString(TryCall(game,"GetResponseMode"))},
    {"response_blocked",TryCall(game,"IsResponsePacketBlocked")},{"hand_zone",Get(input,"m_myHandZone")!=null},
    {"left_down",Get(input,"LeftMouseButtonDown")},{"last_down_object",Get(Get(input,"m_lastObjectMousedDown"),"name")},
    {"opponent_choice",Get(input,"m_isShowingOpponentChoiceUI")},{"system_dialog",Get(universal,"m_systemDialogActive")},
    {"game_dialog",Get(universal,"m_gameDialogActive")},{"notification_dialog",Get(universal,"m_notificationDialogActive")},
    {"local_id",TryCall(local,"GetEntityId")},{"friendly_id",TryCall(friendly,"GetEntityId")},
    {"local_ai",Tag(local,"AI_MAKES_DECISIONS_FOR_PLAYER")},{"local_playstate",Tag(local,"PLAYSTATE")},
    {"cached_mouse_x",Get(Get(universal,"m_mousePosition"),"x")},{"cached_mouse_y",Get(Get(universal,"m_mousePosition"),"y")}};
   var mission=TryCall(game,"GetGameEntity");var card=TryCall(mission,"GetTavernUpgradeButtonCard");var entity=TryCall(card,"GetEntity");
   data["upgrade_input_enabled"]=TryCall(card,"IsInputEnabled");data["upgrade_entity_enabled"]=TryCall(game,"IsEntityInputEnabled",entity);
   data["upgrade_spell_state"]=Convert.ToString(TryCall(TryCall(card,"GetPlaySpell",0),"GetActiveState"));
   foreach(var item in CardInputHit())data[item.Key]=item.Value;
   return data;
  }
  static Dictionary<string,object> CardInputHit(){
   var data=new Dictionary<string,object>();var universal=Singleton("UniversalInputManager");
   var layer=Find("GameLayer");
   if(layer!=null&&universal!=null)foreach(var method in universal.GetType().GetMethods(Flags)) {
    var parameters=method.GetParameters();if(method.Name!="GetInputHitInfo"||parameters.Length!=2||parameters[0].ParameterType!=layer)continue;
    var args=new object[]{Enum.Parse(layer,"CardRaycast"),null};data["card_raycast"]=method.Invoke(universal,args);
    var collider=Get(args[1],"collider");
    data["raycast_object"]=Get(Get(collider,"gameObject"),"name");
    var actor=TryCall(collider,"GetComponentInParent",Find("Actor"));
    // Popup/preview actors can own an Entity without an associated Card.
    var hitEntity=TryCall(actor,"GetEntity")??TryCall(TryCall(actor,"GetCard"),"GetEntity");
    if(hitEntity==null) {
     var standin=TryCall(collider,"GetComponentInParent",Find("CardStandIn"));
     hitEntity=TryCall(Get(standin,"linkedCard"),"GetEntity");
    }
    data["raycast_entity_id"]=Convert.ToString(TryCall(hitEntity,"GetEntityId"));
    data["raycast_actor_instance"]=TryCall(actor,"GetInstanceID");data["raycast_actor_card"]=TryCall(hitEntity,"GetCardId");break;
   }
   return data;
  }
 }
}
