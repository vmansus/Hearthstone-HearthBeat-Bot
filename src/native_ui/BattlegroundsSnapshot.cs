using System;
using System.Collections.Generic;

namespace EmberArk.UiRead {
    public static partial class ReadOnlySnapshot {
        static object MulliganActor(object map,object card) {
            var actor=TryCall(map,"get_Item",card);if(actor!=null)return actor;
            var id=Convert.ToString(TryCall(TryCall(card,"GetEntity"),"GetEntityId"));
            if(String.IsNullOrEmpty(id))return null;
            foreach(var entry in Each(map)) {
                var key=Get(entry,"Key");
                if(Convert.ToString(TryCall(TryCall(key,"GetEntity"),"GetEntityId"))==id)return Get(entry,"Value");
            }
            return null;
        }
        static Dictionary<string,object> HeroCard(object card,object actor,object camera,int height,int position) {
            var entity=TryCall(card,"GetEntity");if(entity==null)return null;
            if(actor==null)actor=TryCall(card,"GetActor");
            var collider=TryCall(actor,"GetCollider");var center=BoundsPoint(collider,camera,height);
            return new Dictionary<string,object>{{"actor_instance",TryCall(actor,"GetInstanceID")},{"collider_enabled",Get(collider,"enabled")},{"actor_point",Point(actor,camera,height)},{"entity_id",Convert.ToString(TryCall(entity,"GetEntityId"))},{"card_id",TryCall(entity,"GetCardId")},{"zone",Convert.ToString(TryCall(entity,"GetZone"))},
                {"position",position},{"locked",Tag(entity,"BACON_LOCKED_MULLIGAN_HERO")},{"point",center??Point(actor,camera,height)},
                {"active",Yes(Get(Get(actor,"gameObject"),"activeInHierarchy"))}};
        }
        static object BaconHeroConfirm(object mulligan,object camera,int height) {
            var widget=Get(mulligan,"mulliganButtonWidget");
            // Modern choose-one owns a separate clickable child; legacy button is parked.
            return Button(Get(widget,"buttonContainer")??widget??TryCall(mulligan,"GetMulliganButton"),camera,height);
        }
        static object BaconMulligan(object game,object input,object camera,int width,int height) {
            var mulligan=Singleton("MulliganManager");var heroes=new List<object>();int position=0;
            var actorMap=Get(mulligan,"choiceHeroActors");
            foreach(var card in Each(TryCall(mulligan,"GetStartingCards"))) {
                position++;var actor=MulliganActor(actorMap,card);
                var data=HeroCard(card,actor,camera,height,position);if(data!=null){data["alternate_actor_found"]=actor!=null;heroes.Add(data);}
            }
            var blocked=TryCall(game,"IsResponsePacketBlocked");var mode=Convert.ToString(TryCall(game,"GetResponseMode"));
            var selected=TryCall(mulligan,"GetSelectedHero");
            return new Dictionary<string,object>{{"schema",1},{"read_only",true},{"width",width},{"height",height},{"game_ready",true},
                {"input_enabled",TryCall(input,"IsInputEnabled")},{"moused_entity_id",Convert.ToString(TryCall(TryCall(TryCall(input,"GetMousedOverCard"),"GetEntity"),"GetEntityId"))},{"game_busy",false},{"input_diagnostics",InputDiagnostics()},{"option_id",Get(TryCall(game,"GetOptionsPacket"),"ID")},
                {"hand",new object[0]},{"board",new object[0]},{"choice",new Dictionary<string,object>{{"shown",false}}},
                {"battlegrounds",new Dictionary<string,object>{{"single",Yes(TryCall(Singleton("GameMgr"),"IsBattlegroundSoloGame"))&&!Yes(TryCall(Singleton("GameMgr"),"IsSpectator"))},
                    {"instance",game.GetHashCode()},{"phase","hero_select"},{"game_over",TryCall(game,"IsGameOver")},{"response_mode",mode},{"response_blocked",blocked},
                    {"response_ready",blocked is bool b&&!b&&mode=="CHOICE"},{"heroes",heroes},{"selected_hero",HeroCard(selected,null,camera,height,0)},{"tentative_hero_id",Convert.ToString(Get(mulligan,"tentativeFallbackChooseOneEntityId"))},{"confirmed_hero_id",Convert.ToString(Get(mulligan,"tentativeConfirmedChooseOneEntityId"))},
                    {"mulligan_type",mulligan==null?null:mulligan.GetType().FullName},{"hero_actor_map_type",actorMap==null?null:actorMap.GetType().FullName},{"hero_actor_map_count",Get(actorMap,"Count")},
                    {"hero_confirm",BaconHeroConfirm(mulligan,camera,height)},{"hero_intro",TryCall(mulligan,"IsMulliganIntroActive")}}}};
        }
        static object ProjectWorld(object vector,object camera,int height) {
            if(vector==null||camera==null)return null;
            var p=Call(camera,"WorldToScreenPoint",vector);
            return new Dictionary<string,object>{{"x",Get(p,"x")},{"y",height-Convert.ToSingle(Get(p,"y"))},{"z",Get(p,"z")}};
        }
        static Dictionary<string,object> BaconControl(object card,object camera,int height) {
            var c=Card(card,camera,height);if(c==null)return null;
            var collider=TryCall(TryCall(card,"GetActor"),"GetCollider");
            var hit=BoundsPoint(collider,camera,height);
            if(hit!=null&&Yes(Get(collider,"enabled")))c["point"]=hit;
            c["collider_enabled"]=Get(collider,"enabled");c["input_enabled"]=TryCall(card,"IsInputEnabled");
            c["entity_input_enabled"]=TryCall(Singleton("GameState"),"IsEntityInputEnabled",TryCall(card,"GetEntity"));
            return c;
        }
        static object Battlegrounds(object game,object player,object opposing,object camera,int height) {
            var manager=Singleton("GameMgr");
            if(!Yes(TryCall(manager,"IsBattlegrounds")))return null;
            var mission=Call(game,"GetGameEntity");var mulligan=Singleton("MulliganManager");
            bool single=Yes(TryCall(manager,"IsBattlegroundSoloGame"))&&!Yes(TryCall(manager,"IsSpectator"));
            bool hero=Yes(TryCall(mulligan,"IsMulliganActive"));
            bool combat=Yes(TryCall(mission,"IsInBattlegroundsCombatPhase"));
            bool recruit=Yes(TryCall(mission,"IsInBattlegroundsShopPhase"));
            var choices=new List<object>();int index=0;
            // choiceHeroActors is Map<Card,Actor>, not a list of actors.
            // StartingCards supplies the ordered identities and includes locked slots.
            foreach(var card in Each(TryCall(mulligan,"GetStartingCards"))) {
                index++;var c=Card(card,camera,height);if(c==null)continue;
                var actor=MulliganActor(Get(mulligan,"choiceHeroActors"),card);
                if(actor!=null){c["point"]=Point(actor,camera,height);c["active"]=Yes(Get(Get(actor,"gameObject"),"activeInHierarchy"));}
                c["position"]=index;c["locked"]=Tag(Call(card,"GetEntity"),"BACON_LOCKED_MULLIGAN_HERO");choices.Add(c);
            }
            var shop=new List<object>();bool frozen=false;
            foreach(var card in Each(Call(Call(opposing,"GetBattlefieldZone"),"GetCards"))) {
                var c=Card(card,camera,height);if(c==null)continue;
                c["input_enabled"]=TryCall(card,"IsInputEnabled");
                c["entity_input_enabled"]=TryCall(game,"IsEntityInputEnabled",TryCall(card,"GetEntity"));
                c["frozen"]=Tag(Call(card,"GetEntity"),"FROZEN");if(Int(c["frozen"])>0)frozen=true;shop.Add(c);
            }
            var hand=Call(player,"GetHandZone");var board=Call(player,"GetBattlefieldZone");
            var entity=Call(player,"GetEntity")??player;
            var moveTargets=new List<object>();
            foreach(var target in Each(TryCall(game,"GetMoveMinionHoverTargetsInPlay"))) {
                var targetCard=TryCall(target,"GetCard")??target;
                var data=BaconControl(targetCard,camera,height);if(data!=null)moveTargets.Add(data);
            }
            var controls=new List<object>();var side=Find("Player+Side");
            if(side!=null&&Enum.IsDefined(side,"FRIENDLY"))foreach(var zone in Each(TryCall(Singleton("ZoneMgr"),"FindZonesForSide",Enum.Parse(side,"FRIENDLY")))) {
                if(zone.GetType().Name!="ZoneGameModeButton")continue;
                var card=Call(zone,"GetFirstCard");var c=BaconControl(card,camera,height);if(c==null)continue;
                c["slot"]=Get(zone,"m_ButtonSlot");
                c["buy_buddy"]=Tag(Call(card,"GetEntity"),"BACON_BUY_BUDDY");
                c["buy_buddy_2"]=Tag(Call(card,"GetEntity"),"BACON_BUY_BUDDY_2");controls.Add(c);
            }
            var blocked=TryCall(game,"IsResponsePacketBlocked");var mode=Convert.ToString(TryCall(game,"GetResponseMode"));
            bool responseReady=blocked is bool b&&!b&&(mode=="OPTION"||mode=="CHOICE"||mode=="SUB_OPTION"||mode=="OPTION_TARGET"||mode=="OPTION_REVERSE_TARGET");
            return new Dictionary<string,object>{
                {"single",single},{"instance",Call(game,"GetHashCode")},{"turn",Tag(mission,"TURN")},
                {"response_ready",responseReady},{"response_mode",mode},{"response_blocked",blocked},
                {"phase",hero?"hero_select":combat?"combat":recruit?"recruit":"unknown"},
                {"game_over",TryCall(game,"IsGameOver")},{"waiting",TryCall(Singleton("EndTurnButton"),"IsInWaitingState")},
                {"tier",TryCall(mission,"GetTechLevelInt")},{"frozen",frozen},
                {"gold",Int(Tag(entity,"RESOURCES"))+Int(Tag(entity,"TEMP_RESOURCES"))-Int(Tag(entity,"RESOURCES_USED"))},
                {"shop",shop},{"heroes",choices},
                {"controls",controls},
                {"move_targets",moveTargets},
                {"selected_hero",Card(TryCall(mulligan,"GetSelectedHero"),camera,height)},
                {"hero_confirm",BaconHeroConfirm(mulligan,camera,height)},
                {"hero_intro",TryCall(mulligan,"IsMulliganIntroActive")},
                {"refresh",BaconControl(TryCall(mission,"GetRefreshButtonCard"),camera,height)},
                {"freeze",BaconControl(TryCall(mission,"GetFreezeButtonCard"),camera,height)},
                {"upgrade",BaconControl(TryCall(mission,"GetTavernUpgradeButtonCard"),camera,height)},
                {"hand_drop",ProjectWorld(TryCall(hand,"GetCardPosition",0,1),camera,height)},
                {"board_drop",ProjectWorld(TryCall(board,"GetCardPosition",0),camera,height)},
                {"board_spacing",TryCall(board,"GetSlotWidth",Math.Max(1,Int(TryCall(board,"GetLayoutSlotCount"))))}
            };
        }
    }
}
