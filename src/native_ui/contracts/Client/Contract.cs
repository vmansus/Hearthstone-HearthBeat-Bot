// Original build-only declarations for the interface surface used by InputBridge.
using System;
using System.Reflection;
using UnityEngine;
[assembly: AssemblyVersion("0.0.0.0")]
public interface IInput {
 bool GetMousePosition(out Vector3 position);
 bool GetAnyKey(out bool value);
 bool GetKey(KeyCode key,out bool value);
 bool GetKeyDown(KeyCode key,out bool value);
 bool GetKeyUp(KeyCode key,out bool value);
 bool GetMouseButton(int button,out bool value);
 bool GetMouseButtonDown(int button,out bool value);
 bool GetMouseButtonUp(int button,out bool value);
}
public class InputCollection {}
public class InactivePlayerKicker {
 public static InactivePlayerKicker Get(){throw new NotSupportedException();}
 public bool IsCheckingForInactivity(){throw new NotSupportedException();}
}
public class PegUI : UnityEngine.Object {public static PegUI Get(){throw new NotSupportedException();}}
