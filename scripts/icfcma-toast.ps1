param(
    [string]$AppId = "ICFCMA.2027.Conference",
    [string]$LaunchUrl = "http://127.0.0.1:8080/admin?view=inbox&lang=ar",
    [switch]$PlaySound
)

$ErrorActionPreference = "Stop"
$startMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$shortcutPath = Join-Path $startMenu "ICFCMA 2027 Notifications.lnk"
$shell = New-Object -ComObject WScript.Shell
if (-not (Test-Path -LiteralPath $shortcutPath)) {
    $shortcut = $shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $shortcut.Arguments = "-NoProfile -WindowStyle Hidden -Command `"Start-Process '$LaunchUrl'`""
    $shortcut.WindowStyle = 7
    $shortcut.Description = "ICFCMA 2027 conference notifications"
    $shortcut.Save()
}

$source = @"
using System;
using System.Runtime.InteropServices;
public static class IcfcmaShortcutAppId {
  [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
  public class CShellLink {}
  [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("000214F9-0000-0000-C000-000000000046")]
  public interface IShellLinkW {
    void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] System.Text.StringBuilder pszFile, int cch, IntPtr pfd, uint fFlags);
    void GetIDList(out IntPtr ppidl);
    void SetIDList(IntPtr pidl);
    void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] System.Text.StringBuilder pszName, int cch);
    void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string pszName);
    void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] System.Text.StringBuilder pszDir, int cch);
    void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string pszDir);
    void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] System.Text.StringBuilder pszArgs, int cch);
    void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string pszArgs);
    void GetHotkey(out short pwHotkey);
    void SetHotkey(short wHotkey);
    void GetShowCmd(out int piShowCmd);
    void SetShowCmd(int iShowCmd);
    void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] System.Text.StringBuilder pszIconPath, int cch, out int piIcon);
    void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string pszIconPath, int iIcon);
    void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string pszPathRel, uint dwReserved);
    void Resolve(IntPtr hwnd, uint fFlags);
    void SetPath([MarshalAs(UnmanagedType.LPWStr)] string pszFile);
  }
  [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("0000010b-0000-0000-C000-000000000046")]
  public interface IPersistFile {
    void GetClassID(out Guid pClassID);
    [PreserveSig] int IsDirty();
    void Load([MarshalAs(UnmanagedType.LPWStr)] string pszFileName, uint dwMode);
    void Save([MarshalAs(UnmanagedType.LPWStr)] string pszFileName, bool fRemember);
    void SaveCompleted([MarshalAs(UnmanagedType.LPWStr)] string pszFileName);
    void GetCurFile([MarshalAs(UnmanagedType.LPWStr)] out string ppszFileName);
  }
  [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")]
  public interface IPropertyStore {
    uint GetCount(out uint cProps);
    uint GetAt(uint iProp, out PropertyKey pkey);
    uint GetValue(ref PropertyKey key, out PropVariant pv);
    uint SetValue(ref PropertyKey key, ref PropVariant pv);
    uint Commit();
  }
  [StructLayout(LayoutKind.Sequential, Pack = 4)]
  public struct PropertyKey {
    public Guid fmtid;
    public uint pid;
  }
  [StructLayout(LayoutKind.Explicit)]
  public struct PropVariant {
    [FieldOffset(0)] public ushort vt;
    [FieldOffset(8)] public IntPtr pointerValue;
  }
  [DllImport("ole32.dll")]
  public static extern int PropVariantClear(ref PropVariant pvar);
  public static void SetAppId(string shortcutPath, string appId) {
    var link = (IShellLinkW)new CShellLink();
    var persist = (IPersistFile)link;
    persist.Load(shortcutPath, 2);
    var store = (IPropertyStore)link;
    var key = new PropertyKey { fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), pid = 5 };
    var pv = new PropVariant { vt = 31, pointerValue = Marshal.StringToCoTaskMemUni(appId) };
    store.SetValue(ref key, ref pv);
    store.Commit();
    persist.Save(shortcutPath, true);
    PropVariantClear(ref pv);
  }
}
"@
if (-not ("IcfcmaShortcutAppId" -as [type])) {
    Add-Type -TypeDefinition $source -Language CSharp
}
[IcfcmaShortcutAppId]::SetAppId($shortcutPath, $AppId)

[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$audio = if ($PlaySound) { '<audio src="ms-winsoundevent:Notification.Default"/>' } else { '<audio silent="true"/>' }
$escapedLaunch = [System.Security.SecurityElement]::Escape($LaunchUrl)
$xmlText = @"
<toast launch="$escapedLaunch" activationType="protocol">
  <visual>
    <binding template="ToastGeneric">
      <text>ICFCMA 2027</text>
      <text>وصلت رسالة مؤتمر جديدة وتحتاج إلى مراجعة المسؤول.</text>
    </binding>
  </visual>
  $audio
</toast>
"@
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($xmlText)
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($AppId)
$setting = [string]$notifier.Setting
if ($setting -ne "Enabled") {
    throw "Windows toast notifier is not enabled: $setting"
}
$notifier.Show($toast)
Start-Sleep -Milliseconds 400
$history = [Windows.UI.Notifications.ToastNotificationManager]::History.GetHistory($AppId)
$historyCount = 0
foreach ($item in $history) { $historyCount++ }
Write-Output ("setting=" + $setting)
Write-Output ("history_count=" + $historyCount)
Write-Output "toast-shown"
