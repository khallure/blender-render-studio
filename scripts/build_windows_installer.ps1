param(
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $RepoRoot

try {
    $VenvDir = Join-Path $RepoRoot ".venv-build"
    $PyExe = Join-Path $VenvDir "Scripts\python.exe"

    if (-not (Test-Path $PyExe)) {
        Write-Host "[1/5] Creating Python 3.12 build virtual environment..."
        uv venv $VenvDir --python 3.12
        if ($LASTEXITCODE -ne 0) { throw "Failed to create .venv-build" }
    }

    Write-Host "[2/5] Installing build dependencies (pywebview, pyinstaller, zstandard, pillow)..."
    uv pip install --python $PyExe pywebview pyinstaller zstandard pillow
    if ($LASTEXITCODE -ne 0) { throw "Failed to install build dependencies" }

    Write-Host "[3/5] Generating rak-render icon..."
    & $PyExe (Join-Path $RepoRoot "scripts\generate_icon.py")
    if ($LASTEXITCODE -ne 0) { throw "Failed to generate app_icon.ico" }

    Write-Host "[4/5] Building desktop application (RakRender.exe) via PyInstaller..."
    $SpecPath = Join-Path $RepoRoot "installer\BlenderRenderStudio.spec"
    & $PyExe -m PyInstaller --noconfirm --clean $SpecPath
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed" }

    $AppExe = Join-Path $RepoRoot "dist\RakRender\RakRender.exe"
    if (-not (Test-Path $AppExe)) { throw "Output $AppExe not found" }
    Write-Host "    App bundle ready: $AppExe"

    if ($SkipInstaller) {
        Write-Host "[5/5] Skipping Inno Setup (-SkipInstaller)."
        exit 0
    }

    $IsccCandidates = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )
    $Iscc = $IsccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $Iscc) {
        $Cmd = Get-Command iscc -ErrorAction SilentlyContinue
        if ($Cmd) { $Iscc = $Cmd.Source }
    }
    if (-not $Iscc) {
        throw "ISCC.exe (Inno Setup 6) not found. Install via: winget install --id JRSoftware.InnoSetup --exact --scope user"
    }

    Write-Host "[5/5] Compiling Windows Setup Installer via Inno Setup..."
    $AppVersion = (& $PyExe -c "from render_studio import __version__; print(__version__)").Trim()
    if ($LASTEXITCODE -ne 0 -or -not $AppVersion) { throw "Failed to read app version" }
    & $Iscc "/DMyAppVersion=$AppVersion" (Join-Path $RepoRoot "installer\setup.iss")
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed" }

    $Installer = Get-ChildItem (Join-Path $RepoRoot "dist\installer\RakRender-Setup-$AppVersion.exe") |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if (-not $Installer) { throw "Setup .exe not found in dist\installer" }
    $Mb = [Math]::Round($Installer.Length / 1MB, 2)
    Write-Host "BUILD_INSTALLER_OK: $($Installer.FullName) ($Mb MB)"
}
finally {
    Pop-Location
}
