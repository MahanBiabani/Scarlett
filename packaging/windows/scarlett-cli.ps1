# Thin launcher: all the logic lives in the Scarlett project itself.
$Config = Join-Path $env:APPDATA 'scarlett-cli\path.txt'

function Die($m) { [Console]::Error.WriteLine("scarlett-cli: $m"); exit 1 }
function Is-Project($d) { $d -and (Test-Path -LiteralPath (Join-Path $d 'backend\plugin_tools\cli.py')) }

if ($args.Count -gt 0 -and $args[0] -eq '--set-path') {
    if ($args.Count -lt 2) { Die 'usage: scarlett-cli --set-path C:\path\to\Scarlett' }
    $dir = Resolve-Path -LiteralPath $args[1] -ErrorAction SilentlyContinue
    if (-not $dir -or -not (Is-Project $dir.Path)) { Die "$($args[1]) is not a Scarlett project with the plugin CLI (try 'git pull' there)" }
    New-Item -ItemType Directory -Force -Path (Split-Path $Config) | Out-Null
    Set-Content -LiteralPath $Config -Value $dir.Path -Encoding UTF8
    Write-Host "Scarlett project: $($dir.Path)"
    exit 0
}

$Root = if (Test-Path -LiteralPath $Config) { (Get-Content -LiteralPath $Config -Encoding UTF8 -TotalCount 1).Trim() }
if ($args.Count -gt 0 -and $args[0] -eq '--show-path') { if ($Root) { $Root; exit 0 } else { Die 'not set yet' } }
if (-not $Root) { Die 'run first: scarlett-cli --set-path C:\path\to\Scarlett' }
if (-not (Is-Project $Root)) { Die "Scarlett is no longer at $Root, run --set-path again" }

# Never fall back to the system Python: dependencies would be installed into it.
$Py = @((Join-Path $Root 'Scarlett_env'), $env:VIRTUAL_ENV) |
    Where-Object { $_ } |
    ForEach-Object { Join-Path $_ 'Scripts\python.exe' } |
    Where-Object { Test-Path -LiteralPath $_ } |
    Select-Object -First 1
if (-not $Py) { Die "no virtual environment found, run install.ps1 in $Root or activate yours first" }

& $Py (Join-Path $Root 'backend\plugin_tools\cli.py') @args
exit $LASTEXITCODE
