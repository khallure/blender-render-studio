$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Src = Join-Path $RepoRoot ".agents\skills\blender-render-studio"
$Dst = Join-Path $HOME ".gemini\config\skills\blender-render-studio"

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Dst) | Out-Null
if (Test-Path $Dst) {
    Remove-Item -Recurse -Force $Dst
}
Copy-Item -Recurse -Force $Src $Dst
Write-Host "OK: Skill blender-render-studio terpasang di $Dst"
