# Run from a freshly extracted Studio 3 portable artifact. Never touch Studio 2.
param([string]$Target='G:\AI-Video-Studio-3',[switch]$CreateDesktopShortcut)
$ErrorActionPreference='Stop'
$Target=[IO.Path]::GetFullPath($Target)
if ([IO.Path]::GetPathRoot($Target) -ne 'G:\' -or !(Test-Path 'G:\')) { throw 'Studio 3 must be on G:.' }
if ([IO.Path]::GetFileName($Target.TrimEnd('\')) -notin @('AI-Video-Studio-3','AI-Video-Studio-3-Privacy','AI-Video-Studio-3-H3')) { throw 'Use a separate AI-Video-Studio-3 directory.' }
if (!(Test-Path (Join-Path $PSScriptRoot 'AI-Video-Studio-3.exe')) -or !(Test-Path (Join-Path $PSScriptRoot '_internal'))) { throw 'Extract the full Studio 3 portable artifact first.' }
if (Test-Path $Target) { throw 'Target already exists; use a clean location. Existing applications were left unchanged.' }
New-Item -ItemType Directory -Path $Target | Out-Null
Copy-Item -Path (Join-Path $PSScriptRoot '*') -Destination $Target -Recurse
$exe=Join-Path $Target 'AI-Video-Studio-3.exe'
$shell=New-Object -ComObject WScript.Shell
$ShortcutName=if ([IO.Path]::GetFileName($Target) -eq 'AI-Video-Studio-3-H3') {'AI Video Studio 3.0 H3.lnk'} elseif ([IO.Path]::GetFileName($Target) -eq 'AI-Video-Studio-3-Privacy') {'AI Video Studio 3.0 Privacy.lnk'} else {'AI Video Studio 3.0.lnk'}
$path=Join-Path $Target $ShortcutName
$link=$shell.CreateShortcut($path)
$link.TargetPath=$exe
$link.WorkingDirectory=$Target
$link.Arguments='--home "'+(Join-Path $Target 'Data')+'"'
$link.Description='AI Video Studio 3.0'
$link.Save()
if ($CreateDesktopShortcut) {
  $shortcut=Join-Path ([Environment]::GetFolderPath('Desktop')) $ShortcutName
  if (Test-Path $shortcut) { throw 'Desktop shortcut already exists. No overwrite.' }
  Copy-Item -LiteralPath $path -Destination $shortcut
}
Write-Host "Installed: $Target. Use AI Video Studio 3.0.lnk."
