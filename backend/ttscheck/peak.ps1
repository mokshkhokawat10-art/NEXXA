# Samples the default Windows audio RENDER endpoint's peak level.
# Non-zero peaks while NEXXA speaks = sound actually leaving the speakers.
param([int]$Seconds = 12, [int]$IntervalMs = 50)

Add-Type -Language CSharp @'
using System;
using System.Runtime.InteropServices;
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
public class MMDeviceEnumerator { }
[ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDeviceEnumerator {
  int EnumAudioEndpoints(int dataFlow, int stateMask, out IntPtr devices);
  int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice device);
}
[ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IMMDevice {
  int Activate(ref Guid iid, int clsCtx, IntPtr p, [MarshalAs(UnmanagedType.IUnknown)] out object iface);
}
[ComImport, Guid("C02216F6-8C67-4B5B-9D00-D008E73E0064"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
public interface IAudioMeterInformation { int GetPeakValue(out float peak); }
public static class Meter {
  static IAudioMeterInformation m;
  public static void Open() {
    IMMDevice dev;
    ((IMMDeviceEnumerator)(new MMDeviceEnumerator())).GetDefaultAudioEndpoint(0, 0, out dev);
    Guid iid = typeof(IAudioMeterInformation).GUID;
    object o; dev.Activate(ref iid, 1, IntPtr.Zero, out o);
    m = (IAudioMeterInformation)o;
  }
  public static float Peak() { float p; m.GetPeakValue(out p); return p; }
}
'@

[Meter]::Open()
$sw = [Diagnostics.Stopwatch]::StartNew()
while ($sw.Elapsed.TotalSeconds -lt $Seconds) {
  "{0:0.000} {1:0.00000}" -f $sw.Elapsed.TotalSeconds, [Meter]::Peak()
  Start-Sleep -Milliseconds $IntervalMs
}
