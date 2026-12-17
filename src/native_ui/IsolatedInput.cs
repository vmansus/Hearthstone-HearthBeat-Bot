// Owned virtual input provider. Uses the client normal input pipeline; no OS input.
using System;
using System.Collections;
using System.Globalization;
using System.Reflection;
using UnityEngine;
namespace EmberArk.UiRead {
 public static class SessionTools {
  sealed class VirtualMouse : IInput {
   internal float last=-100;internal int x,y,positionQueries,downSeen,upSeen;internal bool[] held=new bool[3];
   internal int[] down={-1,-1,-1},up={-1,-1,-1};
   internal bool Live { get {bool live=Time.realtimeSinceStartup-last<2f;if(!live)RestoreFocus();return live;} }
   public bool GetMousePosition(out Vector3 p){positionQueries++;p=new Vector3(x,Screen.height-1-y,0);return Live;}
   public bool GetAnyKey(out bool v){v=false;if(!Live)return false;for(int i=0;i<3;i++)v|=held[i]||down[i]==Time.frameCount||up[i]==Time.frameCount;return v;}
   public bool GetKey(KeyCode k,out bool v){int b=(int)k-(int)KeyCode.Mouse0;if(b>=0&&b<3)return GetMouseButton(b,out v);v=false;return false;}
   public bool GetKeyDown(KeyCode k,out bool v){int b=(int)k-(int)KeyCode.Mouse0;if(b>=0&&b<3)return GetMouseButtonDown(b,out v);v=false;return false;}
   public bool GetKeyUp(KeyCode k,out bool v){int b=(int)k-(int)KeyCode.Mouse0;if(b>=0&&b<3)return GetMouseButtonUp(b,out v);v=false;return false;}
   public bool GetMouseButton(int b,out bool v){v=Live&&b>=0&&b<3&&held[b];return Live;}
   public bool GetMouseButtonDown(int b,out bool v){v=Live&&b>=0&&b<3&&down[b]==Time.frameCount;if(v)downSeen++;return Live;}
   public bool GetMouseButtonUp(int b,out bool v){v=Live&&b>=0&&b<3&&up[b]==Time.frameCount;if(v)upSeen++;return Live;}
   internal void Clear(){for(int i=0;i<3;i++){held[i]=false;down[i]=-1;up[i]=-1;}last=-100;RestoreFocus();}
  }
  static VirtualMouse mouse=new VirtualMouse();
  static bool focusOwned;
  static readonly FieldInfo activityField=typeof(InactivePlayerKicker).GetField("m_activityDetected",BindingFlags.Instance|BindingFlags.NonPublic);
  static bool NotifyClickActivity(){try{var tracker=InactivePlayerKicker.Get();if(tracker!=null&&tracker.IsCheckingForInactivity()&&activityField!=null){activityField.SetValue(tracker,true);return true;}}catch{}return false;}

  static readonly FieldInfo uiFocus=typeof(PegUI).GetField("m_hasFocus",BindingFlags.Instance|BindingFlags.NonPublic);
  static void OwnFocus(){var ui=PegUI.Get();if(ui!=null&&uiFocus!=null){uiFocus.SetValue(ui,true);focusOwned=true;}}
  static void RestoreFocus(){if(!focusOwned)return;focusOwned=false;var ui=PegUI.Get();if(ui!=null&&uiFocus!=null)uiFocus.SetValue(ui,Application.isFocused);}

  static IList Inputs {get {return (IList)typeof(InputCollection).GetField("m_Inputs",BindingFlags.Static|BindingFlags.NonPublic).GetValue(null);}}
  public static string Push(string command){
   try {
    var p=command.Split('|');var op=p[0];
    if(op=="detach"){mouse.Clear();Inputs.Remove(mouse);return "{\"handled\":true}";}
    if(op=="status")return "{\"handled\":true,\"active\":"+(mouse.Live?"true":"false")+",\"frame\":"+Time.frameCount+",\"position_queries\":"+mouse.positionQueries+",\"down_seen\":"+mouse.downSeen+",\"up_seen\":"+mouse.upSeen+",\"provider_index\":"+Inputs.IndexOf(mouse)+",\"application_focused\":"+(Application.isFocused?"true":"false")+",\"pegui_focused\":"+((PegUI.Get()!=null&&uiFocus!=null&&(bool)uiFocus.GetValue(PegUI.Get()))?"true":"false")+"}";
    if(p.Length<5)throw new ArgumentException("invalid_input_command");
    int w=int.Parse(p[1],CultureInfo.InvariantCulture),h=int.Parse(p[2],CultureInfo.InvariantCulture),x=int.Parse(p[3],CultureInfo.InvariantCulture),y=int.Parse(p[4],CultureInfo.InvariantCulture);
    if(w!=Screen.width||h!=Screen.height||x<0||y<0||x>=w||y>=h)throw new ArgumentException("input_geometry_changed");
    int button=p.Length==6?int.Parse(p[5],CultureInfo.InvariantCulture):-1;
    if(op!="move"&&((op!="down"&&op!="up")||button<0||button>2))throw new ArgumentException("invalid_input_phase");
    if(!mouse.Live)mouse.Clear();
    if(!Inputs.Contains(mouse))Inputs.Insert(0,mouse);
    mouse.x=x;mouse.y=y;mouse.last=Time.realtimeSinceStartup;OwnFocus();
    if(op=="down"){if(mouse.held[button])throw new ArgumentException("button_already_down");mouse.held[button]=true;mouse.down[button]=Time.frameCount+1;NotifyClickActivity();}
    if(op=="up"){mouse.held[button]=false;mouse.up[button]=Time.frameCount+1;}
    return "{\"handled\":true,\"active\":true,\"frame\":"+Time.frameCount+"}";
   }catch(Exception e){return "{\"error\":\""+e.GetType().Name+":"+e.Message.Replace("\\","/").Replace("\"","'")+"\"}";}
  }
 }
}
