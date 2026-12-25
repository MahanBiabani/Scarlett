$ErrorActionPreference = 'Stop'

$RepoUrl = if ($env:SCARLETT_REPO) { $env:SCARLETT_REPO } else { 'https://github.com/MahanBiabani/Scarlett.git' }
$RepoBranch = $env:SCARLETT_BRANCH
$InstallDir = if ($env:SCARLETT_DIR) { $env:SCARLETT_DIR } else { Join-Path $env:USERPROFILE 'Projects\Scarlett' }
$VenvName = 'Scarlett_env'
$MinNodeMajor = 18

$SkipSystem = ($env:SCARLETT_SKIP_SYSTEM -eq '1') -or ($args -contains '--skip-system')
$SkipPlaywright = ($env:SCARLETT_SKIP_PLAYWRIGHT -eq '1') -or ($args -contains '--skip-playwright')
$MakeShortcut = ($env:SCARLETT_SHORTCUT -eq '1') -or ($args -contains '--shortcut')

if ($args -contains '--help' -or $args -contains '-h') {
    Write-Host @'
Scarlett installer for Windows

Remote:  irm https://raw.githubusercontent.com/MahanBiabani/Scarlett/main/install.ps1 | iex
Local:   powershell -ExecutionPolicy Bypass -File install.ps1 [options]

Options:
  --shortcut          create a Start Menu shortcut
  --skip-system       do not install Git, Python, Node.js, FFmpeg, VLC, Tesseract with winget
  --skip-playwright   do not download the Playwright browser

Environment (works with the irm | iex form too):
  SCARLETT_DIR, SCARLETT_REPO, SCARLETT_BRANCH, GEMINI_API_KEY,
  SCARLETT_SKIP_SYSTEM=1, SCARLETT_SKIP_PLAYWRIGHT=1, SCARLETT_SHORTCUT=1, PYTHON=C:\path\python.exe
'@
    return
}

function Step($m) { Write-Host ''; Write-Host "==> $m" -ForegroundColor Cyan }
function Ok($m) { Write-Host "  + $m" -ForegroundColor Green }
function Warn($m) { Write-Host "  ! $m" -ForegroundColor Yellow }
function Die($m) { Write-Host "  x $m" -ForegroundColor Red; throw $m }
function Have($n) { [bool](Get-Command $n -ErrorAction SilentlyContinue) }

function Refresh-Path {
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = "$machine;$user"
}

function Run-Native([scriptblock]$Block, [string]$Message) {
    & $Block
    if ($LASTEXITCODE -ne 0) { Die $Message }
}

function Winget-Install($Id, $Label) {
    Write-Host "  Installing $Label ..."
    winget install --id $Id -e --silent --accept-package-agreements --accept-source-agreements | Out-Host
    Refresh-Path
}

function Try-Python($Exe, [string[]]$Extra) {
    try {
        $out = @(& $Exe @Extra -c "import sys; print(sys.executable); print(sys.version_info.major * 100 + sys.version_info.minor)" 2>$null)
        if ($LASTEXITCODE -eq 0 -and $out.Count -ge 2) {
            $ver = [int]$out[1]
            if ($ver -ge 311 -and $ver -le 313) { return [string]$out[0] }
        }
    } catch { }
    return $null
}

function Find-Python {
    if ($env:PYTHON) {
        $p = Try-Python $env:PYTHON @()
        if ($p) { return $p }
    }
    foreach ($v in '-3.12', '-3.13', '-3.11') {
        if (Have 'py') {
            $p = Try-Python 'py' @($v)
            if ($p) { return $p }
        }
    }
    if (Have 'python') {
        $p = Try-Python 'python' @()
        if ($p) { return $p }
    }
    return $null
}

function Node-Ok {
    if (-not (Have 'node') -or -not (Have 'npm.cmd')) { return $false }
    $major = [int](node -p "process.versions.node.split('.')[0]")
    return ($major -ge $MinNodeMajor)
}

function Find-Vlc {
    foreach ($d in $env:ProgramFiles, ${env:ProgramFiles(x86)}) {
        if ($d -and (Test-Path (Join-Path $d 'VideoLAN\VLC\libvlc.dll'))) { return $true }
    }
    return $false
}

Step 'System tools'
if ($SkipSystem) {
    Warn 'Skipped (--skip-system)'
} else {
    if (-not (Have 'winget')) {
        Die 'winget not found. Install "App Installer" from the Microsoft Store, or re-run with --skip-system after installing Git, Python 3.12, Node.js LTS, FFmpeg and VLC yourself.'
    }
    if (-not (Have 'git')) { Winget-Install 'Git.Git' 'Git' }
    if (-not (Find-Python)) { Winget-Install 'Python.Python.3.12' 'Python 3.12' }
    if (-not (Node-Ok)) { Winget-Install 'OpenJS.NodeJS.LTS' 'Node.js LTS' }
    if (-not (Have 'ffmpeg')) { Winget-Install 'Gyan.FFmpeg' 'FFmpeg' }
    if (-not (Find-Vlc)) { Winget-Install 'VideoLAN.VLC' 'VLC' }
    Winget-Install 'Microsoft.VCRedist.2015+.x64' 'Visual C++ Runtime'
    # Optional, for reading text on screen. Its installer does not add it to PATH.
    $tessDir = Join-Path $env:ProgramFiles 'Tesseract-OCR'
    $tessExe = Join-Path $tessDir 'tesseract.exe'
    if (-not (Have 'tesseract')) {
        if (-not (Test-Path $tessExe)) { Winget-Install 'UB-Mannheim.TesseractOCR' 'Tesseract OCR' }
        if (Test-Path $tessExe) {
            $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
            if (($userPath -split ';') -notcontains $tessDir) {
                [Environment]::SetEnvironmentVariable('Path', (@($userPath, $tessDir) | Where-Object { $_ }) -join ';', 'User')
            }
            Refresh-Path
        } else {
            Warn 'Tesseract was not installed; reading text on screen will be unavailable'
        }
    }
    Ok 'System tools ready'
}

if (-not (Have 'git')) { Die 'git is required' }

Step 'Repository'
$Root = $null
if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot 'backend\server.py')) -and (Test-Path (Join-Path $PSScriptRoot 'package.json'))) {
    $Root = $PSScriptRoot
    Ok "Using the repository this script lives in: $Root"
} elseif ((Test-Path (Join-Path $PWD 'backend\server.py')) -and (Test-Path (Join-Path $PWD 'package.json'))) {
    $Root = (Get-Location).Path
    Ok "Using the repository in the current directory: $Root"
} elseif (Test-Path (Join-Path $InstallDir '.git')) {
    $Root = $InstallDir
    $dirty = git -C $Root status --porcelain
    if (-not $dirty) {
        git -C $Root pull --ff-only
        if ($LASTEXITCODE -eq 0) { Ok "Updated existing clone: $Root" } else { Warn "Could not fast-forward $Root, continuing with what is there" }
    } else {
        Warn "Local changes in $Root, skipping git pull"
    }
} else {
    if ((Test-Path $InstallDir) -and (Get-ChildItem $InstallDir -Force | Select-Object -First 1)) {
        Die "$InstallDir exists and is not an empty Scarlett clone. Set SCARLETT_DIR to another location."
    }
    New-Item -ItemType Directory -Force -Path (Split-Path $InstallDir -Parent) | Out-Null
    $cloneArgs = @('clone')
    if ($RepoBranch) { $cloneArgs += @('--branch', $RepoBranch) }
    $cloneArgs += @($RepoUrl, $InstallDir)
    Run-Native { git @cloneArgs } 'git clone failed'
    $Root = $InstallDir
    Ok "Cloned into $Root"
}

if (-not ((Test-Path (Join-Path $Root 'backend\server.py')) -and (Test-Path (Join-Path $Root 'package.json')))) {
    Die "$Root does not look like the Scarlett repository"
}

$Venv = Join-Path $Root $VenvName
$VenvPy = Join-Path $Venv 'Scripts\python.exe'

Step "Python virtual environment ($VenvName)"
if ((Test-Path $VenvPy)) {
    & $VenvPy -c 'import sys' 2>$null
    if ($LASTEXITCODE -ne 0) {
        Warn "Existing $VenvName is broken, recreating"
        Remove-Item -Recurse -Force $Venv
    }
}
if (-not (Test-Path $VenvPy)) {
    $py = Find-Python
    if (-not $py) { Die 'Python 3.11 to 3.13 not found. Install Python 3.12 or set PYTHON=C:\path\to\python.exe' }
    Run-Native { & $py -m venv $Venv } 'Could not create the virtual environment'
}
Ok "Using $(& $VenvPy --version)"

Step 'Python dependencies'
$reqFile = Join-Path $env:TEMP 'scarlett-requirements.txt'
$lines = Get-Content (Join-Path $Root 'requirements.txt') | Where-Object {
    $t = $_.Trim()
    $t -and ($t -notmatch '(?i)^(ddgs|browser-use|browser_use)$')
}
$lines += @('paho-mqtt>=2.0', 'ddgs', 'browser-use>=1.0,<2', 'pycaw', 'comtypes')
Set-Content -Path $reqFile -Value $lines -Encoding ASCII

Run-Native { & $VenvPy -m pip install --disable-pip-version-check --upgrade pip setuptools wheel } 'pip upgrade failed'
Run-Native { & $VenvPy -m pip install --disable-pip-version-check -r $reqFile } 'Installing Python packages failed'
Remove-Item $reqFile -ErrorAction SilentlyContinue
Ok 'Python packages installed'

Step 'Playwright browser'
if ($SkipPlaywright) {
    Warn 'Skipped (--skip-playwright)'
} else {
    & $VenvPy -m playwright install chromium
    if ($LASTEXITCODE -eq 0) { Ok 'Chromium installed for Playwright' } else { Warn "Playwright download failed. Retry: $VenvPy -m playwright install chromium" }
}

Step 'backend\.env'
$envFile = Join-Path $Root 'backend\.env'
$example = Join-Path $Root 'backend\.env.example'
if (Test-Path $envFile) {
    Ok 'Already exists, left untouched'
} else {
    if (-not (Test-Path $example)) { Die 'backend\.env.example is missing' }
    $key = $env:GEMINI_API_KEY
    if (-not $key -and [Environment]::UserInteractive) {
        $key = Read-Host '  Gemini API key (Enter to skip)'
    }
    $out = foreach ($l in Get-Content $example) {
        if ($l -match '^OS=') { 'OS=Windows' }
        elseif ($key -and $l -match '^GEMINI_API_KEY=') { "GEMINI_API_KEY=$key" }
        else { $l }
    }
    [IO.File]::WriteAllLines($envFile, [string[]]$out, (New-Object Text.UTF8Encoding $false))
    if ($key) { Ok 'Created with your Gemini key' } else { Warn 'Created without a Gemini key, set GEMINI_API_KEY in backend\.env' }
}

Step 'Frontend dependencies'
if (-not (Node-Ok)) { Die "Node.js $MinNodeMajor+ with npm is required. Open a new terminal after installing it, or install it from https://nodejs.org" }
Push-Location $Root
try {
    if (Test-Path 'package-lock.json') {
        & npm.cmd ci --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { Run-Native { & npm.cmd install --no-audit --no-fund } 'npm install failed' }
    } else {
        Run-Native { & npm.cmd install --no-audit --no-fund } 'npm install failed'
    }
} finally {
    Pop-Location
}
$electronPath = Join-Path $Root 'node_modules\electron\path.txt'
if (-not (Test-Path $electronPath)) {
    Warn 'Electron binary is missing (npm 12+ blocks install scripts), fetching it now'
    & node (Join-Path $Root 'node_modules\electron\install.js')
}
if (-not (Test-Path $electronPath)) {
    Warn "Electron's installer exited without extracting the binary on Node $(node -v), extracting the downloaded zip directly"
    $pkgDir = Join-Path $Root 'node_modules\electron'
    $version = (Get-Content (Join-Path $pkgDir 'package.json') -Raw | ConvertFrom-Json).version
    $cacheRoot = if ($env:electron_config_cache) { $env:electron_config_cache } elseif ($env:ELECTRON_CACHE) { $env:ELECTRON_CACHE } else { Join-Path $env:LOCALAPPDATA 'electron\Cache' }
    $zip = Get-ChildItem -Path $cacheRoot -Recurse -Filter "electron-v$version-win32-*.zip" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($zip) {
        $dist = Join-Path $pkgDir 'dist'
        Expand-Archive -Path $zip.FullName -DestinationPath $dist -Force
        $typedefs = Join-Path $dist 'electron.d.ts'
        if (Test-Path $typedefs) { Move-Item $typedefs (Join-Path $pkgDir 'electron.d.ts') -Force }
        [IO.File]::WriteAllText($electronPath, 'electron.exe')
    }
}
if (-not (Test-Path $electronPath)) { Die 'Electron download failed. Set ELECTRON_MIRROR=https://npmmirror.com/mirrors/electron/ and re-run' }
Ok 'Node packages installed'

Step 'Launcher'
$startCmd = Join-Path $Root 'Start-Scarlett.cmd'
$cmdText = @"
@echo off
cd /d "%~dp0"
call $VenvName\Scripts\activate.bat
call npm.cmd run dev
"@
Set-Content -Path $startCmd -Value $cmdText -Encoding ASCII
Ok "Created $startCmd"
if ($MakeShortcut) {
    $lnkDir = Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'
    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut((Join-Path $lnkDir 'Scarlett.lnk'))
    $lnk.TargetPath = $startCmd
    $lnk.WorkingDirectory = $Root
    $lnk.WindowStyle = 7
    $lnk.Save()
    Ok 'Created Start Menu shortcut'
}

Step 'Verification'
$checkPy = Join-Path $env:TEMP 'scarlett-check.py'
Set-Content -Path $checkPy -Encoding ASCII -Value @'
import importlib, sys, warnings
warnings.filterwarnings("ignore")
mods = "fastapi socketio uvicorn dotenv aiohttp requests numpy cv2 mediapipe PIL mss psutil pyaudio build123d chess ddgs browser_use paho.mqtt vlc zeroconf playwright googleapiclient google_auth_oauthlib google.genai mutagen pyautogui pycaw".split()
bad = []
for name in mods:
    try:
        importlib.import_module(name)
    except Exception as exc:
        bad.append(f"{name} ({type(exc).__name__}: {exc})")
print("\n".join(bad))
'@
$missing = (& $VenvPy $checkPy 2>$null) -join "`n"
Remove-Item $checkPy -ErrorAction SilentlyContinue
if ($missing.Trim()) {
    Warn 'These modules failed to import:'
    $missing -split "`n" | ForEach-Object { Write-Host "      $_" }
} else {
    Ok 'All Python modules import correctly'
}
if (-not (Have 'ffmpeg')) { Warn 'ffmpeg is not in PATH yet. Open a new terminal if you just installed it' }

Write-Host ''
Write-Host "Done. Scarlett is installed in $Root" -ForegroundColor Green
Write-Host ''
Write-Host 'Run it:'
Write-Host "  $startCmd"
Write-Host ''
Write-Host 'Or manually:'
Write-Host "  cd $Root"
Write-Host "  $VenvName\Scripts\activate"
Write-Host '  npm run dev'
Write-Host ''
Write-Host 'On Windows Electron starts the Python backend itself, so no second terminal is needed.'
Write-Host 'proxychains does not exist on Windows; use a system-wide proxy or VPN if you need one.'
