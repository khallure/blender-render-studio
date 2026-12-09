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
        Write-Host "[1/5] Membuat virtual environment build Python 3.12..."
        uv venv $VenvDir --python 3.12
        if ($LASTEXITCODE -ne 0) { throw "Gagal membuat .venv-build" }
    }

    Write-Host "[2/5] Memasang dependency build (pywebview, pyinstaller, zstandard, pillow)..."
    uv pip install --python $PyExe pywebview pyinstaller zstandard pillow
    if ($LASTEXITCODE -ne 0) { throw "Gagal install dependency build" }

    Write-Host "[3/5] Membuat ikon aplikasi..."
    & $PyExe (Join-Path $RepoRoot "scripts\generate_icon.py")
    if ($LASTEXITCODE -ne 0) { throw "Gagal generate app_icon.ico" }

    Write-Host "[4/5] Membangun aplikasi desktop (.exe) via PyInstaller..."
    $SpecPath = Join-Path $RepoRoot "installer\BlenderRenderStudio.spec"
    & $PyExe -m PyInstaller --noconfirm --clean $SpecPath
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build gagal" }

    $AppExe = Join-Path $RepoRoot "dist\BlenderRenderStudio\BlenderRenderStudio.exe"
    if (-not (Test-Path $AppExe)) { throw "Output $AppExe tidak ditemukan" }
    Write-Host "    App bundle siap: $AppExe"

    if ($SkipInstaller) {
        Write-Host "[5/5] Skip Inno Setup (-SkipInstaller)."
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
        throw "ISCC.exe (Inno Setup 6) tidak ditemukan. Jalankan: winget install --id JRSoftware.InnoSetup --exact --scope user"
    }

    Write-Host "[5/5] Mengompilasi Windows Setup Installer via Inno Setup..."
    $AppVersion = (& $PyExe -c "from render_studio import __version__; print(__version__)").Trim()
    if ($LASTEXITCODE -ne 0 -or -not $AppVersion) { throw "Gagal membaca versi aplikasi" }
    & $Iscc "/DMyAppVersion=$AppVersion" (Join-Path $RepoRoot "installer\setup.iss")
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation gagal" }

    $Installer = Get-ChildItem (Join-Path $RepoRoot "dist\installer\BlenderRenderStudio-Setup-$AppVersion.exe") |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if (-not $Installer) { throw "File Setup.exe tidak ditemukan di dist\installer" }
    $Mb = [Math]::Round($Installer.Length / 1MB, 2)
    Write-Host "BUILD_INSTALLER_OK: $($Installer.FullName) ($Mb MB)"
}
finally {
    Pop-Location
}
