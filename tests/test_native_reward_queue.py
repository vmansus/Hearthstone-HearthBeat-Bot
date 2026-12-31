"""Run the actual reward adapter against isolated, original fake UI objects."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from xml.sax.saxutils import escape

HARNESS = r'''
using System;
using System.Collections.Generic;
using System.Reflection;
using EmberArk.UiRead;
public class SceneMgr { public static string mode="GAMEPLAY";public static SceneMgr Get()=>new SceneMgr(); public string GetMode()=>mode; }
public class GameMgr { public static bool spectator; public static GameMgr Get()=>new GameMgr(); public bool IsSpectator()=>spectator;
 public static string type="GT_RANKED";
 public string GetGameType(){if(SceneMgr.mode!="GAMEPLAY")throw new Exception("match not initialised");return type;} }
public class Options { public static object GetFormatType()=>throw new Exception("options not initialised"); }
public class GameState { public static bool over=true; public static GameState Get()=>new GameState(); public bool IsGameOver()=>over; }
public class EndGameScreen {
 public static EndGameScreen s_instance=new EndGameScreen(); public bool m_shown=true; public bool m_isShowingTrackRewards=false;
 public GameObject gameObject=new GameObject(); public PegUIElement m_hitbox=new PegUIElement();
 public Button m_continueText=new Button();public int m_inputBlocker; public bool m_playingBlockingAnim;
 public int exits;
 public bool m_haveShownTwoScoop=true;
 public object m_currentlyShowingReward;
 public bool m_isShowingRankChange;
 public void ContinueButtonPress_PrevMode(UIEvent e){exits++;}
 public bool m_isShowingRankedCardBackProgress;
 public RankedCardBackProgressDisplay m_rankedCardBackProgress;
 public void Closed(){m_isShowingRankedCardBackProgress=false;}
}
public class Reward {
 public enum Kind {NONE,CARD_BACK,GOLD,REWARD_LIST}
 public class Model {public Kind RewardType=Kind.CARD_BACK;}
 public Model Data=new Model();
 public bool IsShown=true,m_ready=true;
 public Button m_clickCatcher=new Button(false);
 public GameObject gameObject=new GameObject();
 public List<object> m_clickListeners=new List<object>(),m_hideListeners=new List<object>();
 public virtual void Hide(bool animate){throw new Exception("do not hide rewards directly");}
}
public class CardBackReward:Reward {}
public class CustomReward:Reward {public override void Hide(bool animate){}}
public enum UIEventType {RELEASE}
public class PegUIElement {
 public GameObject gameObject=new GameObject();
 public UnityEngine.Collider GetComponent(Type type)=>new UnityEngine.Collider();
 public Dictionary<UIEventType,List<Action<UIEvent>>> m_eventListeners=new Dictionary<UIEventType,List<Action<UIEvent>>>();
 public bool enabled=true;
 public bool IsEnabled()=>enabled;
 public bool IsEnabled(UIEventType type)=>enabled;
 private bool IsScrolling()=>false;
}
public class ResultChild {
 public Action m_closedCallback=EndGameScreen.s_instance.Closed;
 public GameObject gameObject=new GameObject();
 public int calls;
 public void OnClick(UIEvent e){if(e==null)throw new Exception("missing event");calls++;}
}
public class UniversalInputManager {
 public static UniversalInputManager instance=new UniversalInputManager();
 public static UniversalInputManager Get()=>instance;
 public bool m_gameDialogActive;
}
public class SeasonEndDialog:UnityEngine.Object {
 public GameObject gameObject=>alive?new GameObject():throw new Exception("destroyed dialog was read");
}
public class MulliganManager {
 public class Card {
  public int id;
  public Card GetEntity()=>this;
  public int GetEntityId()=>id;
  public string GetCardId()=>id==5?"GAME_005":"real";
 }
 public static MulliganManager Get()=>new MulliganManager();
 public bool IsMulliganActive()=>true;
 public bool[] m_handCardsMarkedForReplace={true,false,true,false};
 public List<Card> GetStartingCards()=>new List<Card>{new Card{id=1},new Card{id=2},new Card{id=3},new Card{id=4},new Card{id=5}};
}
public class DialogManager {
 public static DialogManager instance=new DialogManager();
 public static DialogManager Get()=>instance;
 public bool m_loadingDialog;
 public Queue<object> m_dialogRequests=new Queue<object>();
 public object m_currentDialog;
}
public class Button {
 public bool enabled=true;
 public GameObject gameObject=new GameObject();
 public Button(bool active=true){gameObject.activeInHierarchy=active;}
}
public class AlertPopup {
 public class PopupInfo {
  public string m_text="An unfamiliar notice",m_responseDisplay="OK",m_okText;
  public object m_responseUserData,m_responseCallback;
 }
 public enum Response { OK }
 public PopupInfo info=new PopupInfo(),m_updateInfo;
 public PopupInfo GetInfo()=>info;
 public Button m_okayButton=new Button(),m_confirmButton=new Button(false),m_cancelButton=new Button(false);
 public GameObject gameObject=new GameObject();
 public string m_showAnimState="FINISHED";
 public bool m_wasPressed;
 public List<object> m_hideListeners=new List<object>(),m_hiddenOrDestroyedListeners=new List<object>();
 public int presses;
 public bool IsShown()=>true;
 void ButtonPress(Response value){presses++;}
}
public class UIEvent { public UIEvent(UIEventType type,PegUIElement element){} }
public class AnimationState {public bool enabled=true;public string ActiveStateName="Idle";}
public class RankedCardBackProgressDisplay {
 public bool IsReady=true,m_isDebugShow=false;
 public GameObject gameObject=new GameObject();
 public Action m_closedCallback=EndGameScreen.s_instance.Closed;
 public AnimationState m_fsm=new AnimationState();
 public int clicks;
 void OnClick(UIEvent evt){clicks++;}
}
public class GameObject { public bool activeInHierarchy=true; }
public class RewardList { public bool ChooseOne; }
public class Model { public RewardList RewardList=new RewardList(); }
public class Widget {
 public bool IsReady=true; public bool IsChangingStates; public Model model=new Model();
 public bool GetDataModel(int key,out Model value){value=model;return true;}
}
namespace UnityEngine {
 public class Collider {public bool enabled=true;}
 public class Object {
  public bool alive=true;
  public static implicit operator bool(Object obj)=>obj!=null && obj.alive;
  public static object[] views=new object[0]; public static object[] FindObjectsOfType(Type type)=>views;
 }
}
namespace Hearthstone.Progression {
 public class RewardScroll {
  public GameObject gameObject=new GameObject(); public Widget m_widget=new Widget(); public int closes;
  public Action onHide;public bool ignoreHide;
  public void Hide(bool animation){closes++;if(!ignoreHide)m_widget.IsChangingStates=true;onHide?.Invoke();}
 }
 public class Presenter { public static bool showing=true;public bool IsShowingReward()=>showing; }
 public class RewardTrackManager { public static RewardTrackManager Get()=>new RewardTrackManager(); public Presenter GetRewardPresenter()=>new Presenter(); }
}
public class Program {
 static MethodInfo method=typeof(SessionTools).GetMethod("TryRewardScroll",BindingFlags.Static|BindingFlags.NonPublic);
 static Dictionary<string,object> Poll(){
  var result=new Dictionary<string,object>{{"scene","GAMEPLAY"}};
  bool found=(bool)method.Invoke(null,new object[]{result});result["found"]=found;return result;
 }
 static void Check(bool condition,string message){if(!condition)throw new Exception(message);}
 static void Elapse(){
  typeof(SessionTools).GetField("cardBackReadyAt",BindingFlags.Static|BindingFlags.NonPublic)
    .SetValue(null,System.Diagnostics.Stopwatch.GetTimestamp()-3L*System.Diagnostics.Stopwatch.Frequency);
 }
 static void CheckCardBack(){
  var screen=EndGameScreen.s_instance;
  screen.m_isShowingRankedCardBackProgress=true;
  var view=screen.m_rankedCardBackProgress=new RankedCardBackProgressDisplay();
  var first=SessionTools.ContinueEndGame();
  Check(first.Contains("ranked_card_back_progress") && first.Contains("\"click_required\":false") && view.clicks==0,first);
  Elapse();GameState.over=false;SessionTools.ContinueEndGame();GameState.over=true;
  Elapse();GameMgr.spectator=true;SessionTools.ContinueEndGame();GameMgr.spectator=false;
  Elapse();GameMgr.type="GT_CASUAL";SessionTools.ContinueEndGame();GameMgr.type="GT_RANKED";
  Elapse();view.m_closedCallback=new EndGameScreen().Closed;SessionTools.ContinueEndGame();view.m_closedCallback=screen.Closed;
  Elapse();view.IsReady=false;SessionTools.ContinueEndGame();view.IsReady=true;
  SessionTools.ContinueEndGame();Check(view.clicks==0,"card back clicked before stable ranked result");
  Elapse();var sent=SessionTools.ContinueEndGame();
  Check(view.clicks==1&&sent.Contains("card_back_close_submitted"),sent);
  Elapse();Check(SessionTools.ContinueEndGame().Contains("card_back_close_pending")&&view.clicks==1,"repeated close");
  var next=screen.m_rankedCardBackProgress=new RankedCardBackProgressDisplay();
  SessionTools.ContinueEndGame();Check(next.clicks==0,"next display inherited previous timer");
  Elapse();SessionTools.ContinueEndGame();Check(next.clicks==1,"next display remained blocked");
  next.m_closedCallback();
 }
 static void AgePrompt(){
  typeof(SessionTools).GetField("continueSince",BindingFlags.Static|BindingFlags.NonPublic)
    .SetValue(null,System.Diagnostics.Stopwatch.GetTimestamp()-6L*System.Diagnostics.Stopwatch.Frequency);
 }
 static void CheckPrompt(){
  var screen=EndGameScreen.s_instance;var hit=screen.m_hitbox;
  var child=new ResultChild();
  var actions=hit.m_eventListeners[UIEventType.RELEASE]=new List<Action<UIEvent>>{child.OnClick};
  var initial=SessionTools.ContinueEndGame();
  Check(initial.Contains("continue_owner") && child.calls==0,initial);
  AgePrompt();GameState.over=false;SessionTools.ContinueEndGame();GameState.over=true;
  AgePrompt();actions.Add(new ResultChild().OnClick);SessionTools.ContinueEndGame();actions.RemoveAt(1);
  AgePrompt();screen.m_inputBlocker=1;SessionTools.ContinueEndGame();screen.m_inputBlocker=0;
  AgePrompt();child.m_closedCallback=new EndGameScreen().Closed;SessionTools.ContinueEndGame();child.m_closedCallback=screen.Closed;
  AgePrompt();hit.enabled=false;SessionTools.ContinueEndGame();hit.enabled=true;
  AgePrompt();screen.m_continueText.gameObject.activeInHierarchy=false;SessionTools.ContinueEndGame();
  screen.m_continueText.gameObject.activeInHierarchy=true;
  SessionTools.ContinueEndGame();AgePrompt();
  DialogManager.instance.m_currentDialog=new Button();SessionTools.ContinueEndGame();DialogManager.instance.m_currentDialog=null;
  SessionTools.ContinueEndGame();Check(child.calls==0 && screen.exits==0,"unsafe or premature release");
  AgePrompt();var sent=SessionTools.ContinueEndGame();
  Check(sent.Contains("continue_release_submitted") && sent.Contains("\"click_required\":false") && child.calls==1,sent);
  AgePrompt();Check(SessionTools.ContinueEndGame().Contains("continue_release_pending")&&child.calls==1,"repeat release");
  actions[0]=screen.ContinueButtonPress_PrevMode;screen.m_isShowingRankChange=true;
  SessionTools.ContinueEndGame();AgePrompt();SessionTools.ContinueEndGame();
  Check(screen.exits==0,"released parent before child was ready");
  var overlay=new ResultChild();actions.Add(overlay.OnClick);
  SessionTools.ContinueEndGame();AgePrompt();SessionTools.ContinueEndGame();
  Check(screen.exits==0 && overlay.calls==1,"did not isolate topmost child");
  actions.RemoveAt(1);screen.m_isShowingRankChange=false;
  SessionTools.ContinueEndGame();Check(screen.exits==0,"new page inherited release timer");
  AgePrompt();SessionTools.ContinueEndGame();Check(screen.exits==1,"parent prompt not advanced");
 }
 static void CheckPassiveReward(){
  var screen=EndGameScreen.s_instance;
  var actions=screen.m_hitbox.m_eventListeners[UIEventType.RELEASE];
  actions.Clear();actions.Add(screen.ContinueButtonPress_PrevMode);
  screen.exits=0;
  var reward=new CardBackReward();screen.m_currentlyShowingReward=reward;
  void Blocked(){
   SessionTools.ContinueEndGame();AgePrompt();var r=SessionTools.ContinueEndGame();
   Check(r.Contains("\"click_required\":false") && !r.Contains("continue_release_submitted") && screen.exits==0,r);
  }
  reward.m_ready=false;Blocked();reward.m_ready=true;
  reward.IsShown=false;Blocked();reward.IsShown=true;
  reward.m_clickCatcher.gameObject.activeInHierarchy=true;Blocked();reward.m_clickCatcher.gameObject.activeInHierarchy=false;
  reward.m_clickListeners.Add(new object());Blocked();reward.m_clickListeners.Clear();
  reward.m_hideListeners.Add(new object());Blocked();reward.m_hideListeners.Clear();
  reward.Data.RewardType=Reward.Kind.REWARD_LIST;Blocked();reward.Data.RewardType=Reward.Kind.CARD_BACK;
  actions.Add(new ResultChild().OnClick);Blocked();actions.RemoveAt(1);
  screen.m_currentlyShowingReward=new CustomReward();Blocked();
  screen.m_currentlyShowingReward=new object();Blocked();
  screen.m_currentlyShowingReward=reward;
  GameState.over=false;Blocked();GameState.over=true;
  screen.m_isShowingRankChange=true;Blocked();screen.m_isShowingRankChange=false;
  screen.m_haveShownTwoScoop=false;Blocked();screen.m_haveShownTwoScoop=true;
  foreach(var item in new Reward[]{reward,new CardBackReward(),new Reward{Data=new Reward.Model{RewardType=Reward.Kind.GOLD}}}){
   screen.m_currentlyShowingReward=item;
   var first=SessionTools.ContinueEndGame();int before=screen.exits;
   Check(first.Contains("passive_reward") && first.Contains("\"click_required\":false") && !first.Contains("continue_release_submitted"),first);
   AgePrompt();var sent=SessionTools.ContinueEndGame();
   Check(sent.Contains("continue_release_submitted") && screen.exits==before+1,sent);
   AgePrompt();var pending=SessionTools.ContinueEndGame();
   Check(pending.Contains("continue_release_pending")&&screen.exits==before+1,pending);
  }
  screen.m_currentlyShowingReward=null;
  SessionTools.ContinueEndGame();Check(screen.exits==3,"clicked underlying page on reward exit");
 }
 static void CheckSeasonDialog(){
  var d=new SeasonEndDialog();
  DialogManager.instance.m_currentDialog=d;
  UniversalInputManager.instance.m_gameDialogActive=true;
  SceneMgr.mode="HUB";
  Check(SessionTools.EnterConstructed().Contains("season_dialog"),"entered lobby with active season dialog");
  d.alive=false;
  Check(SessionTools.EnterConstructed().Contains("stale_season_dialog"),"missed stale lobby dialog");
  SceneMgr.mode="GAMEPLAY";
  Check(SessionTools.ResultDialogStatus().Contains("stale_game_dialog"),"read destroyed object during status");
  Check(SessionTools.ContinueEndGame().Contains("stale_game_dialog"),"clicked through stale dialog");
  UniversalInputManager.instance.m_gameDialogActive=false;
  Check(SessionTools.ResultDialogStatus().Contains("\"dialog_present\":false"),"released dialog continued blocking");
  DialogManager.instance.m_currentDialog=null;
  var marks=typeof(SessionTools).GetMethod("MulliganMarks",BindingFlags.Static|BindingFlags.NonPublic);
  var flags=(Dictionary<string,object>)marks.Invoke(null,new object[]{MulliganManager.Get()});
  Check(flags.Count==4 && (bool)flags["1"] && !(bool)flags["2"] && (bool)flags["3"] && !flags.ContainsKey("5"),"wrong hand marks");
 }
 static void CheckNotice(){
  DialogManager.instance.m_loadingDialog=true;
  Check(SessionTools.ContinueEndGame().Contains("dialog_transition"),"clicked while loading a dialog");
  DialogManager.instance.m_loadingDialog=false;
  DialogManager.instance.m_dialogRequests.Enqueue(new object());
  Check(SessionTools.ContinueEndGame().Contains("end_game"),"deferred lobby dialog blocked results");
  DialogManager.instance.m_dialogRequests.Clear();
  var popup=new AlertPopup();DialogManager.instance.m_currentDialog=popup;
  SessionTools.ResultDialogStatus();
  GameState.over=false;SessionTools.ContinueEndGame();GameState.over=true;
  GameMgr.spectator=true;SessionTools.ContinueEndGame();GameMgr.spectator=false;
  popup.info.m_responseDisplay="CONFIRM_CANCEL";SessionTools.ContinueEndGame();popup.info.m_responseDisplay="OK";
  popup.info.m_responseCallback=new object();SessionTools.ContinueEndGame();popup.info.m_responseCallback=null;
  popup.m_hideListeners.Add(new object());SessionTools.ContinueEndGame();popup.m_hideListeners.Clear();
  popup.info.m_okText="Buy";SessionTools.ContinueEndGame();popup.info.m_okText=null;
  popup.m_confirmButton.gameObject.activeInHierarchy=true;SessionTools.ContinueEndGame();popup.m_confirmButton.gameObject.activeInHierarchy=false;
  popup.m_showAnimState="IN_PROGRESS";SessionTools.ContinueEndGame();popup.m_showAnimState="FINISHED";
  popup.m_updateInfo=new AlertPopup.PopupInfo();SessionTools.ContinueEndGame();popup.m_updateInfo=null;
  Check(popup.presses==0,"interactive or incomplete dialog accepted");
  var sent=SessionTools.ContinueEndGame();Check(sent.Contains("passive_result_notice") && popup.presses==1,sent);
  SessionTools.ContinueEndGame();Check(popup.presses==1,"duplicate confirmation");
  popup.info=new AlertPopup.PopupInfo();SessionTools.ContinueEndGame();Check(popup.presses==2,"next notice skipped");
  DialogManager.instance.m_currentDialog=null;
 }
 public static void Main(){
  var first=new Hearthstone.Progression.RewardScroll();UnityEngine.Object.views=new object[]{first};
  var a=Poll();Check(first.closes==1,"non-track quest reward was skipped");
  Check((bool)a["reward_pending"],"one close released the entire queue");
  long sequence=(long)a["reward_close_sequence"];
  Check((bool)a["reward_close_confirmed"],"close transition was not observed");
  // Pool reuses the exact same scroll and model for another identical reward.
  typeof(SessionTools).GetField("nextRewardSubmission",BindingFlags.Static|BindingFlags.NonPublic).SetValue(null,DateTime.MinValue);
  first.m_widget.IsChangingStates=false;
  var b=Poll();Check(first.closes==2,"pooled second reward was skipped");
  Check((long)b["reward_close_sequence"]>sequence,"pooled reward was not progress");
  var second=new Hearthstone.Progression.RewardScroll();
  UnityEngine.Object.views=new object[]{first,second};
  var c=Poll();Check(second.closes==1&&first.closes==2,"outgoing animation blocked next ready reward");
  first.m_widget.IsChangingStates=false;second.m_widget.IsChangingStates=false;
  var ambiguous=Poll();Check(first.closes==2&&second.closes==1&&(bool)ambiguous["reward_pending"],"ambiguous visible rewards were clicked");
  UnityEngine.Object.views=new object[]{second};second.m_widget.model.RewardList.ChooseOne=true;
  var choice=Poll();Check(second.closes==1&&(bool)choice["reward_pending"],"choice reward was automatically acknowledged");
  second.m_widget.model.RewardList.ChooseOne=false;EndGameScreen.s_instance.m_shown=false;
  Check(!(bool)Poll()["found"]&&second.closes==1,"live game received reward input");
  EndGameScreen.s_instance.m_shown=true;GameMgr.spectator=true;
  Check(!(bool)Poll()["found"]&&second.closes==1,"spectator received reward input");
  GameMgr.spectator=false;UnityEngine.Object.views=new object[0];
  var gap=Poll();Check((bool)gap["found"]&&(bool)gap["reward_pending"],"presenter animation gap released the queue");
  var stuck=new Hearthstone.Progression.RewardScroll();stuck.ignoreHide=true;UnityEngine.Object.views=new object[]{stuck};
  var pending=Poll();Check(!(bool)pending["reward_close_confirmed"],"submission was mistaken for a close acknowledgement");
  Poll();Check(stuck.closes==1,"unconfirmed close was spammed without waiting");
  // The outgoing callback clears a shared flag after its listener has already
  // made the next reward page visible. Do not lose that second page.
  var outgoing=new Hearthstone.Progression.RewardScroll();
  var incoming=new Hearthstone.Progression.RewardScroll();
  EndGameScreen.s_instance.m_isShowingTrackRewards=true;
  outgoing.onHide=()=>{
   UnityEngine.Object.views=new object[]{incoming};
   Hearthstone.Progression.Presenter.showing=false;
  };
  incoming.onHide=()=>{EndGameScreen.s_instance.m_isShowingTrackRewards=false;};
  UnityEngine.Object.views=new object[]{outgoing};Poll();
  var continued=Poll();
  Check(incoming.closes==1&&!EndGameScreen.s_instance.m_isShowingTrackRewards,"next visible reward skipped because presenter flag cleared");
  Check(!(bool)continued["reward_presenter_showing"],"presenter/view mismatch not reproduced");
  UnityEngine.Object.views=new object[0];Check(!(bool)Poll()["found"],"empty reward queue was not released");
  CheckCardBack();
  CheckPrompt();
  CheckPassiveReward();
  CheckNotice();
  CheckSeasonDialog();
  SceneMgr.mode="HUB";Check(SessionTools.StartupState().Contains("HUB"),"lobby readiness depended on match/options state");
  SceneMgr.mode="TOURNAMENT";Check(SessionTools.StartupState().Contains("TOURNAMENT"),"deck scene not recognised");
  SceneMgr.mode="GAMEPLAY";Check(SessionTools.StartupState().Contains("GT_RANKED"),"live game type missing");
  SceneMgr.mode="";Check(SessionTools.StartupState().Contains("startup_scene_unavailable"),"unknown scene was silently ready");
  Console.WriteLine("Reward queue adapter scenarios passed.");
 }
}
'''


class NativeRewardQueueTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('dotnet'), 'Requires the .NET SDK (installed in CI)')
    def test_real_adapter_drains_pooled_and_overlapping_reward_views(self):
        root=Path(__file__).resolve().parents[1]
        project=root/'src/native_ui/EmberArk.SessionTools.csproj'
        with tempfile.TemporaryDirectory(prefix='hearthbeat-rewards-') as directory:
            folder=Path(directory)
            (folder/'Program.cs').write_text(HARNESS,encoding='utf8')
            (folder/'Harness.csproj').write_text(
                '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType>'
                '<TargetFramework>net8.0</TargetFramework></PropertyGroup><ItemGroup>'
                '<ProjectReference Include="'+escape(str(project),{'"':'&quot;'})+'" />'
                '</ItemGroup></Project>',encoding='utf8')
            result=subprocess.run(['dotnet','run','--project',str(folder/'Harness.csproj'),
                '--configuration','Release','--nologo'],capture_output=True,text=True,timeout=180)
            self.assertEqual(result.returncode,0,result.stdout+'\n'+result.stderr)
            self.assertIn('Reward queue adapter scenarios passed.',result.stdout)
