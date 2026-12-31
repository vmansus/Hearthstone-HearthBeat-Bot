using System;
using System.Collections.Generic;
namespace EmberArk.UiRead {
 public static partial class SessionTools {
  static object concedeMatch,concedeMenu,openedConcedeMatch,openedConcedeMenu,openedConcedeBar,concedeDialogInfo;
  public static string ConcedeMenuStep(string command){
   try{
    if(command!="status"&&command!="prepare"&&command!="submit"&&command!="existing_only"&&command!="dismiss")throw new ArgumentException("invalid_concede_command");
    var game=One("GameState");var manager=One("GameMgr");var scene=Convert.ToString(Call(One("SceneMgr"),"GetMode"));
    bool over=Convert.ToBoolean(Call(game,"IsGameOver")),requested=Convert.ToBoolean(Call(game,"WasConcedeRequested"));
    var result=new Dictionary<string,object>{{"operation","concede_menu_step"},{"scene",scene},{"game_over",over},{"requested",requested},{"handled",false},
     {"width",Get(Find("UnityEngine.Screen"),"width")},{"height",Get(Find("UnityEngine.Screen"),"height")}};
    var match=Call(game,"GetGameEntity");string type=Convert.ToString(Call(manager,"GetGameType"));
    if(scene!="GAMEPLAY"||game==null||match==null||Convert.ToBoolean(Call(manager,"IsSpectator"))||(type!="GT_RANKED"&&type!="GT_CASUAL")){
     result["reason"]="unsupported_context";return Json(result);
    }
    if(over||requested)return Json(result);
    var bar=One("BnetBar");var menu=Get(bar,"m_gameMenu")??One("GameMenu");var button=Get(menu,"m_concedeButton");
    bool shown=Convert.ToBoolean(Call(menu,"GameMenuIsShown"));
    bool enabled=shown&&Convert.ToBoolean(Get(Get(button,"gameObject"),"activeInHierarchy"))&&Call(button,"IsEnabled") is bool available&&available;
    result["menu_shown"]=shown;result["button_ready"]=enabled;
    result["bar_available"]=bar!=null;result["menu_available"]=menu!=null;result["menu_loading"]=Get(bar,"m_gameMenuLoading");
    if(command=="status")return Json(result);
    if(command=="prepare"&&shown)return Json(result);
    var dialog=Get(One("DialogManager"),"m_currentDialog");
    if(DestroyedView(dialog)){
     var reason=DialogBlock();
     if(reason!=null){result["reason"]=reason;return Json(result);}
     dialog=null;
    }
    if(dialog!=null&&Convert.ToBoolean(Get(Get(dialog,"gameObject"),"activeInHierarchy"))){
     if(command=="prepare"){result["reason"]="dialog_active";return Json(result);}
     var info=Call(dialog,"GetInfo");var callback=Get(info,"m_responseCallback") as Delegate;
     bool own=ReferenceEquals(match,concedeMatch)&&callback!=null&&ReferenceEquals(callback.Target,concedeMenu)&&callback.Method.Name=="OnConcededWarningAlertAnswered";
     result["reason"]=own?"concede_confirmation":"unrelated_dialog";
     var confirm=Get(dialog,command=="dismiss"?"m_cancelButton":"m_confirmButton");
     if(!own||dialog.GetType().Name!="AlertPopup"||Convert.ToString(Get(info,"m_responseDisplay"))!="CONFIRM_CANCEL"||
        !Convert.ToBoolean(Get(Get(confirm,"gameObject"),"activeInHierarchy"))||!Convert.ToBoolean(Get(confirm,"enabled"))||ReferenceEquals(info,concedeDialogInfo))return Json(result);
     var handler=dialog.GetType().GetMethod("ButtonPress",F);if(handler==null||handler.GetParameters().Length!=1)return Json(result);
     concedeDialogInfo=info;handler.Invoke(dialog,new[]{Enum.Parse(handler.GetParameters()[0].ParameterType,command=="dismiss"?"CANCEL":"CONFIRM")});
     result["handled"]=true;result["confirmation_submitted"]=command!="dismiss";result["requested"]=Call(game,"WasConcedeRequested");return Json(result);
    }
    if(command=="dismiss"){
     if(shown&&ReferenceEquals(match,openedConcedeMatch)&&ReferenceEquals(bar,openedConcedeBar)){Call(bar,"HideGameMenu");result["handled"]=true;}
     return Json(result);
    }
    if(ReferenceEquals(match,concedeMatch)){result["reason"]="awaiting_client_confirmation";return Json(result);}
    if(!shown){
     if((command=="submit"||command=="prepare")&&bar!=null){
      if(Convert.ToBoolean(Call(game,"IsInTargetMode"))||Call(One("InputManager"),"GetHeldCard")!=null){result["reason"]="cancel_selection_required";return Json(result);}
      if(Convert.ToBoolean(Get(bar,"m_gameMenuLoading")))return Json(result);
      if(!(Call(bar,"AreButtonsEnabled") is bool active&&active)){result["reason"]="menu_button_unavailable";return Json(result);}
      var open=bar.GetType().GetMethod("OnMenuButtonReleased",F);
      if(open==null||open.GetParameters().Length!=1){result["reason"]="menu_opener_unavailable";return Json(result);}
      // The menu prefab is created lazily by the normal BnetBar callback.
      open.Invoke(bar,new object[]{null});openedConcedeMatch=match;openedConcedeBar=bar;openedConcedeMenu=Get(bar,"m_gameMenu");
      result["menu_opened"]=true;result["handled"]=true;
     }
     return Json(result);
    }
    if(!enabled)return Json(result);
    var pressed=menu.GetType().GetMethod("ConcedeButtonPressed",F);if(pressed==null||pressed.GetParameters().Length!=1)return Json(result);
    // Normal menu callback retains the client's concession/warning checks.
    // Record the attempt before invocation: uncertain outcomes are not replayed.
    concedeMatch=match;concedeMenu=menu;concedeDialogInfo=null;
    pressed.Invoke(menu,new object[]{null});result["handled"]=true;result["button_submitted"]=true;result["requested"]=Call(game,"WasConcedeRequested");
    return Json(result);
   }catch(Exception error){return "{\"error\":"+Q(error.GetBaseException().Message)+"}";}
  }
 }
}
