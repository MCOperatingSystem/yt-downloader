# Puts ffmpeg and ffprobe for Windows in the folder "tools" (BtbN's GPL builds, which have x264).
# Their "latest" release is remade every day and is missing for a while then, so the newest
# release that has the file is looked up, a few times.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$headers = @{ Authorization = "Bearer $env:GH_TOKEN" }
$got = $false
$win = if ([System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture -eq "Arm64") { "winarm64" } else { "win64" }
for ($try = 1; $try -le 4 -and -not $got; $try++) {
  try {
    $rels = Invoke-RestMethod -Headers $headers "https://api.github.com/repos/BtbN/FFmpeg-Builds/releases?per_page=10"
    # a finished version (n8.0) before the development one (master, N-...)
    $urls = $rels | ForEach-Object { $_.assets } | Where-Object { $_.name -match "^ffmpeg-.*-$win-gpl-shared(-[0-9.]+)?\.zip`$" } |
      Sort-Object -Stable { if ($_.name -match '^ffmpeg-n\d') { 0 } else { 1 } } | ForEach-Object { $_.browser_download_url }
  } catch { Write-Warning "Couldn't list ffmpeg builds: $_"; $urls = @() }
  foreach ($u in $urls) {
    try { Write-Host "ffmpeg from $u"; Invoke-WebRequest $u -OutFile ffmpeg.zip; $got = $true; break }
    catch { Write-Warning "Couldn't get ${u}: $_" }
  }
  if (-not $got) { Start-Sleep -Seconds (30 * $try) }
}
if (-not $got) { throw "No ffmpeg build for Windows could be downloaded." }
Expand-Archive ffmpeg.zip -DestinationPath ffmpeg-x -Force
New-Item -ItemType Directory -Force tools | Out-Null
Get-ChildItem ffmpeg-x -Recurse -Include ffmpeg.exe, ffprobe.exe, *.dll | Copy-Item -Destination tools
Remove-Item ffmpeg.zip, ffmpeg-x -Recurse
& tools\ffmpeg.exe -hide_banner -version | Select-Object -First 1
