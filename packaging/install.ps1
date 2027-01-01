# Adds Aladdin to the Start menu and to the list of installed apps, for this user only.
# With -Remove it takes both away again and deletes the app folder. Settings in .aladdin,
# the models, web search and the voice programs are not touched.
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$folder = $PSScriptRoot
$exe = Join-Path $folder 'Aladdin.exe'
$link = Join-Path ([Environment]::GetFolderPath('Programs')) 'Aladdin.lnk'
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Aladdin'

if ($Remove) {
    Add-Type -AssemblyName System.Windows.Forms
    $yes = [System.Windows.Forms.MessageBox]::Show(
        "Remove Aladdin from this laptop? Your settings and models stay.", 'Aladdin', 'YesNo', 'Question', 'Button2')
    if ($yes -ne 'Yes') { exit 0 }
    if (Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq (Join-Path $folder 'pythonw.exe') }) {
        [void][System.Windows.Forms.MessageBox]::Show('Close Aladdin first, then try again.', 'Aladdin')
        exit 1
    }
    Remove-Item -LiteralPath $link -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $key -Recurse -ErrorAction SilentlyContinue
    # Only a folder that the build made, and nothing that was added to it later.
    if ((Test-Path -LiteralPath $exe) -and (Test-Path -LiteralPath (Join-Path $folder 'python311._pth'))) {
        Set-Location $env:SystemRoot
        foreach ($part in 'Lib', 'DLLs') { Remove-Item -LiteralPath (Join-Path $folder $part) -Recurse -Force -ErrorAction SilentlyContinue }
        foreach ($part in 'Aladdin.exe', 'pythonw.exe', 'python311.dll', 'python3.dll', 'vcruntime140.dll', 'vcruntime140_1.dll',
                 'python311._pth', 'Python-license.txt', 'install.cmd', 'install.ps1') {
            Remove-Item -LiteralPath (Join-Path $folder $part) -Force -ErrorAction SilentlyContinue
        }
        if (-not (Get-ChildItem -LiteralPath $folder -Force)) { Remove-Item -LiteralPath $folder }
    }
    exit 0
}

if (-not (Test-Path -LiteralPath $exe)) { throw "Aladdin.exe is not in $folder" }
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
$shortcut.TargetPath = $exe
$shortcut.WorkingDirectory = $folder
$shortcut.Description = 'Aladdin'
$shortcut.Save()
# The same name that the window gives itself, so that the taskbar shows and pins it as Aladdin.
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class AppName {
    [StructLayout(LayoutKind.Sequential, Pack = 4)] public struct Key { public Guid Format; public uint Id; }
    [StructLayout(LayoutKind.Explicit, Size = 24)] public struct Value { [FieldOffset(0)] public ushort Type; [FieldOffset(8)] public IntPtr Text; }
    [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface Store { void GetCount(out uint n); void GetAt(uint n, out Key key); void GetValue(ref Key key, out Value value); void SetValue(ref Key key, ref Value value); void Commit(); }
    [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = false)]
    static extern void SHGetPropertyStoreFromParsingName(string path, IntPtr context, int flags, ref Guid kind, [MarshalAs(UnmanagedType.Interface)] out Store store);
    public static void Set(string path, string name) {
        var kind = typeof(Store).GUID; Store store;
        SHGetPropertyStoreFromParsingName(path, IntPtr.Zero, 2, ref kind, out store);
        var key = new Key { Format = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), Id = 5 };
        var value = new Value { Type = 31, Text = Marshal.StringToCoTaskMemUni(name) };
        store.SetValue(ref key, ref value); store.Commit();
        Marshal.FreeCoTaskMem(value.Text); Marshal.ReleaseComObject(store);
    }
}
'@
[AppName]::Set($link, 'Aladdin.Desktop')
$size = [int]((Get-ChildItem -LiteralPath $folder -Recurse -File | Measure-Object Length -Sum).Sum / 1KB)
if (-not (Test-Path $key)) { [void](New-Item -Path $key) }
$values = @{
    DisplayName = 'Aladdin'; DisplayVersion = '0.1.0'; DisplayIcon = $exe; InstallLocation = $folder
    UninstallString = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$folder\install.ps1`" -Remove"
}
foreach ($name in $values.Keys) { Set-ItemProperty -Path $key -Name $name -Value $values[$name] }
foreach ($name in 'NoModify', 'NoRepair') { Set-ItemProperty -Path $key -Name $name -Value 1 -Type DWord }
Set-ItemProperty -Path $key -Name EstimatedSize -Value $size -Type DWord
"Aladdin is in the Start menu now."
