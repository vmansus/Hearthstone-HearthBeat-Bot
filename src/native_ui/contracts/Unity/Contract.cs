// Original build-only API declarations. No Unity implementation or game assets.
using System;
using System.Reflection;
[assembly: AssemblyVersion("0.0.0.0")]
namespace UnityEngine {
 public class Object {
  public static bool operator ==(Object a,Object b){throw new NotSupportedException();}
  public static bool operator !=(Object a,Object b){throw new NotSupportedException();}
  public override bool Equals(object value){throw new NotSupportedException();}
  public override int GetHashCode(){throw new NotSupportedException();}
 }
 public struct Vector3 {public Vector3(float x,float y,float z){throw new NotSupportedException();}}
 public enum KeyCode {Mouse0=323}
 public static class Screen {
  public static int width {get {throw new NotSupportedException();}}
  public static int height {get {throw new NotSupportedException();}}
 }
 public static class Time {
  public static int frameCount {get {throw new NotSupportedException();}}
  public static float realtimeSinceStartup {get {throw new NotSupportedException();}}
 }
 public static class Application {public static bool isFocused {get {throw new NotSupportedException();}}}
}
