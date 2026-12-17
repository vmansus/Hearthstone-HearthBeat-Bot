using System;
using System.Collections.Generic;

namespace EmberArk.UiRead {
    public static partial class SessionTools {
        public static string ConcedeBaconTest(){
            try {
                var game=One("GameState");var manager=One("GameMgr");var scene=Convert.ToString(Call(One("SceneMgr"),"GetMode"));
                bool over=Call(game,"IsGameOver") is bool ended&&ended;
                bool requested=Call(game,"WasConcedeRequested") is bool sent&&sent;
                var result=new Dictionary<string,object>{{"operation","concede_bacon_test"},{"scene",scene},{"game_over",over},{"requested",requested},{"game_instance",game==null?null:(object)game.GetHashCode()}};
                if(scene!="GAMEPLAY")return Json(result);
                if(!(Call(manager,"IsBattlegroundSoloGame") is bool single)||!single||Convert.ToBoolean(Call(manager,"IsSpectator")))throw new InvalidOperationException("concede_test_requires_single_battlegrounds");
                if(!over&&!requested){Call(game,"Concede");result["requested"]=Call(game,"WasConcedeRequested");}
                return Json(result);
            }catch(Exception e){return "{\"error\":"+Q(e.GetBaseException().Message)+"}";}
        }
        public static string BaconTestState(){
            var game=One("GameState");
            return Json(new Dictionary<string,object>{{"operation","bacon_test_state"},{"scene",Convert.ToString(Call(One("SceneMgr"),"GetMode"))},
                {"game_over",Call(game,"IsGameOver")},{"requested",Call(game,"WasConcedeRequested")},{"game_instance",game==null?null:(object)game.GetHashCode()}});
        }
        public static string EnsureBaconSolo(){return BaconSolo(false);}
        public static string StartBaconSolo(){return BaconSolo(true);}
        static string BaconSolo(bool start) {
            try {
                var manager=One("GameMgr");var scene=Convert.ToString(Call(One("SceneMgr"),"GetMode"));
                var result=new Dictionary<string,object>{{"operation",start?"start_bacon_solo":"ensure_bacon_solo"},{"scene",scene},{"confirmed",false},{"started",false}};
                if(Convert.ToBoolean(Call(manager,"IsFindingGame"))){result["finding_game"]=true;return Json(result);}
                if(scene=="HUB"&&!start){
                    var hub=Call(One("SceneMgr"),"GetScene");var type=Find("Hub");
                    if(type==null||hub==null||!type.IsInstanceOfType(hub))throw new InvalidOperationException("hub_scene_unavailable");
                    var callback=type.GetMethod("HandleBaconButtonPressed",F);
                    if(callback==null)throw new InvalidOperationException("hub_bacon_callback_unavailable");
                    callback.Invoke(hub,new object[0]);result["navigation_submitted"]=true;return Json(result);
                }
                if(scene=="TOURNAMENT"&&!start){Call(One("DeckPickerTrayDisplay"),"OnNavigateBack");return Json(result);}
                if(scene!="BACON")return Json(result);
                if(Convert.ToBoolean(Call(One("PartyManager"),"IsInParty")))throw new InvalidOperationException("solo_mode_requires_no_party");
                var display=Get(Find("BaconDisplay"),"m_instance");var lobby=One("BaconLobbyMgr");
                var model=Call(display,"GetBaconLobbyDataModel");var mode=Convert.ToString(Call(lobby,"GetBattlegroundsGameMode"));
                bool single=mode=="solo"&&Get(model,"BattlegroundsInDuosMode") is bool duo&&!duo;
                if(!single){if(!start&&mode=="duos")Call(display,"ToggleDuosRelease",new object[]{null});return Json(result);}
                result["confirmed"]=true;
                var button=Get(display,"m_playButton");
                bool enabled=Call(button,"IsEnabled") is bool active&&active;
                result["play_enabled"]=enabled;
                if(start&&enabled){Call(display,"PlayButtonRelease",new object[]{null});result["submitted"]=true;}
                return Json(result);
            }catch(Exception e){return "{\"error\":"+Q(e.GetBaseException().Message)+"}";}
        }
    }
}
