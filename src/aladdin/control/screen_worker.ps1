# Takes one picture of the screen or of one window, and either reads its text or saves it as a
# file. screen.py runs this. Everything used here is a part of Windows, and nothing is sent.
param(
    [long]$Window = 0,      # 0 is the whole screen
    [string]$Hide = '',     # windows to paint over, such as password managers
    [string]$Save = ''      # a new PNG file; without it the text is printed as JSON
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing, System.Runtime.WindowsRuntime
Add-Type -Namespace Screen -Name Api -MemberDefinition @'
[StructLayout(LayoutKind.Sequential)] public struct Place { public int Left, Top, Right, Bottom; }
[DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value);
[DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr window, out Place place);
[DllImport("user32.dll")] public static extern bool IsIconic(IntPtr window);
[DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr window, IntPtr canvas, uint flags);
[DllImport("user32.dll")] public static extern int GetSystemMetrics(int which);
'@
[void][Screen.Api]::SetProcessDpiAwarenessContext([IntPtr](-4))  # or the picture is cut off

$place = New-Object Screen.Api+Place
if ($Window) {
    if ([Screen.Api]::IsIconic($Window)) { throw 'The window is minimized.' }
    if (-not [Screen.Api]::GetWindowRect($Window, [ref]$place)) { throw 'The window is closed.' }
    $left, $top = $place.Left, $place.Top
    $width, $height = ($place.Right - $left), ($place.Bottom - $top)
} else {
    $left, $top, $width, $height = 76, 77, 78, 79 | ForEach-Object { [Screen.Api]::GetSystemMetrics($_) }
}
$picture = New-Object Drawing.Bitmap $width, $height, ([Drawing.Imaging.PixelFormat]::Format32bppPArgb)
$canvas = [Drawing.Graphics]::FromImage($picture)
if ($Window) {
    $handle = $canvas.GetHdc()
    $done = [Screen.Api]::PrintWindow($Window, $handle, 2)  # also works when others cover it
    $canvas.ReleaseHdc($handle)
    if (-not $done) { throw 'This window does not allow a picture.' }
} else {
    $canvas.CopyFromScreen($left, $top, 0, 0, $picture.Size)
    foreach ($hidden in $Hide.Split(',', [StringSplitOptions]::RemoveEmptyEntries)) {
        if ([Screen.Api]::GetWindowRect([IntPtr][long]$hidden, [ref]$place)) {
            $canvas.FillRectangle([Drawing.Brushes]::Black, $place.Left - $left, $place.Top - $top,
                $place.Right - $place.Left, $place.Bottom - $place.Top)
        }
    }
}

if ($Save) {
    $file = New-Object IO.FileStream $Save, ([IO.FileMode]::CreateNew)  # never replaces a file
    $picture.Save($file, [Drawing.Imaging.ImageFormat]::Png)
    $file.Dispose()
    exit 0
}

# Small letters are read better when they are twice as large.
$scale = [Math]::Min(2, 9000 / [Math]::Max($width, $height))
$large = New-Object Drawing.Bitmap ([int]($width * $scale)), ([int]($height * $scale)), $picture.PixelFormat
$canvas = [Drawing.Graphics]::FromImage($large)
$canvas.InterpolationMode = 'HighQualityBicubic'
$canvas.DrawImage($picture, 0, 0, $large.Width, $large.Height)
$area = New-Object Drawing.Rectangle 0, 0, $large.Width, $large.Height
$data = $large.LockBits($area, 'ReadOnly', $large.PixelFormat)
$bytes = New-Object byte[] ($data.Stride * $large.Height)
[Runtime.InteropServices.Marshal]::Copy($data.Scan0, $bytes, 0, $bytes.Length)
$large.UnlockBits($data)

[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
[void][Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType = WindowsRuntime]
$reader = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $reader) { throw 'Windows has no text reading for your language.' }
$buffer = [Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::AsBuffer($bytes)
$ready = [Windows.Graphics.Imaging.SoftwareBitmap]::CreateCopyFromBuffer(
    $buffer, 'Bgra8', $large.Width, $large.Height, 'Premultiplied')
$wait = [WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' } | Select-Object -First 1
$task = $wait.MakeGenericMethod([Windows.Media.Ocr.OcrResult]).Invoke($null, @($reader.RecognizeAsync($ready)))
$json = ConvertTo-Json -Compress -InputObject @(foreach ($line in $task.Result.Lines) { $line.Text })
$output = [Console]::OpenStandardOutput()
$answer = [Text.Encoding]::UTF8.GetBytes($json)
$output.Write($answer, 0, $answer.Length)
