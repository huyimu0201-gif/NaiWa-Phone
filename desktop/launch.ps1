# SPDX-License-Identifier: Apache-2.0
# Launch from a source checkout. No installs, profile changes, shortcuts or client writes.
[CmdletBinding()]
param(
    [switch]$Real,
    [switch]$Preflight,
    [switch]$IsolatedDemo,
    [string]$Server,
    [string]$Adb,
    [string]$Companion,
    [ValidateRange(1024, 65535)][int]$RemotePort,
    [string]$RemoteHost,
    [string[]]$DisableTool = @(),
    [switch]$CompanionOnly,
    [switch]$Release,
    [switch]$VerifyWebView,
    [switch]$NoBuild
)

$ErrorActionPreference = 'Stop'
function Resolve-NaiWaFile([string]$Name) {
    $file = Get-Item -LiteralPath $Name -ErrorAction Stop
    if ($file.PSIsContainer) {throw 'Expected a file.'}
    $file.FullName
}

function Find-NaiWaPython {
    if ($env:NAIWA_PYTHON) {
        $candidates = @(Resolve-NaiWaFile $env:NAIWA_PYTHON)
    } else {
        $candidates = @(Get-Command python.exe -All -CommandType Application -ErrorAction SilentlyContinue |
            Where-Object { $_.Version -ge [version]'3.11.0.0' -and $_.Source -notlike '*\WindowsApps\*' } |
            Select-Object -ExpandProperty Source -Unique)
    }
    $probe = "import importlib.util as u,sys;sys.exit(0 if sys.version_info >= (3,11) and all(u.find_spec(x) for x in ('PIL','aiohttp','tomlkit')) else 1)"
    foreach ($candidate in $candidates) {
        if ([IO.Path]::GetExtension($candidate) -ne '.exe') {continue}
        & $candidate -I -B -X utf8 -c $probe
        if ($LASTEXITCODE -eq 0) {return $candidate}
    }
    throw 'Select Python 3.11+ with Pillow, aiohttp and tomlkit via NAIWA_PYTHON.'
}

function Find-NaiWaRustTools([string]$Python) {
    # GNU targets need dlltool and windres even when Cargo has a fully qualified linker.
    $triple = (& rustc.exe -vV | Select-String '^host: (.*)$').Matches.Groups[1].Value
    if ($triple -notlike '*-windows-gnu') { return }
    $envName = 'CARGO_TARGET_' + $triple.ToUpperInvariant().Replace('-', '_') + '_LINKER'
    $linker = [Environment]::GetEnvironmentVariable($envName)
    if (-not $linker) {
        $cargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $HOME '.cargo' }
        $probe = "import sys,tomllib;print(tomllib.load(open(sys.argv[1],'rb')).get('target',{}).get(sys.argv[2],{}).get('linker',''))"
        foreach ($name in 'config','config.toml') {
            $config = Join-Path $cargoHome $name
            if (Test-Path -LiteralPath $config -PathType Leaf) {
                $linker = & $Python -I -B -c $probe $config $triple
                break
            }
        }
    }
    if ($linker -and [IO.Path]::IsPathRooted($linker)) {
        $bin = Split-Path -Parent $linker
        if ((Test-Path -LiteralPath (Join-Path $bin 'dlltool.exe') -PathType Leaf) -and
            (Test-Path -LiteralPath (Join-Path $bin 'windres.exe') -PathType Leaf)) { return $bin }
    }
}

if (($RemotePort -or $RemoteHost -or $DisableTool) -and (-not $Real -or $Preflight)) {
    throw 'Remote and tool options require the real Android service.'
}
if ($RemoteHost -and -not $RemotePort) {throw '-RemoteHost requires -RemotePort.'}
if ($RemotePort -and -not $env:NAIWA_REMOTE_TOKEN) {throw 'Provide NAIWA_REMOTE_TOKEN in the launch environment.'}
if ($Preflight) {
    if ($Real -or $IsolatedDemo -or $VerifyWebView -or $Companion -or $CompanionOnly) {
        throw '-Preflight is offline. Supply only -Server and optionally -Adb.'
    }
    if (-not $Server) {throw '-Preflight requires -Server pointing to the official scrcpy 5.2 server.'}
    if (-not $Adb) {
        $Adb = (Get-Command adb.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    }
    $python = Find-NaiWaPython
    $check = Join-Path (Split-Path -Parent $PSScriptRoot) 'tools/desktop_preflight.py'
    & $python -I -B -X utf8 $check --adb (Resolve-NaiWaFile $Adb) --server (Resolve-NaiWaFile $Server)
    if ($LASTEXITCODE -ne 0) { throw 'Offline preflight failed.' }
    return
}
if ($VerifyWebView -and ($NoBuild -or $Real)) { throw '-VerifyWebView builds and runs only an isolated demo.' }
if ($IsolatedDemo -and $Real) { throw 'An isolated demo cannot use real devices.' }
if (-not $Real -and ($Server -or $Adb -or $Companion -or $CompanionOnly)) {
    throw 'Real device options require -Real. The default is an isolated demo.'
}
if ($CompanionOnly -and -not $Companion) {throw '-CompanionOnly requires -Companion.'}
$python = Find-NaiWaPython
$entry = Resolve-NaiWaFile (Join-Path (Split-Path -Parent $PSScriptRoot) 'run.py')
$arguments = @('--python', $python, '--source', $entry)
if ($Real) {
    $arguments += '--real'
    if ($RemotePort) {$arguments += @('--remote-port', [string]$RemotePort)}
    if ($RemoteHost) {$arguments += @('--remote-host', $RemoteHost)}
    foreach ($tool in $DisableTool) {$arguments += @('--disable-tool', $tool)}
    if ($Server) {$arguments += @('--server', (Resolve-NaiWaFile $Server))}
    if ($Adb) {$arguments += @('--adb', (Resolve-NaiWaFile $Adb))}
    if ($Companion) {$arguments += @('--companion', (Resolve-NaiWaFile $Companion))}
    if ($CompanionOnly) {$arguments += '--companion-only'}
} else {
    $arguments += '--demo'
    if ($IsolatedDemo) { $arguments += '--isolated-demo' }
}

Push-Location -LiteralPath $PSScriptRoot
$savedPath = $env:PATH
$savedPython = $env:NAIWA_PYTHON
$savedConfig = $env:TAURI_CONFIG
$savedRemote = $env:NAIWA_REMOTE_TOKEN
try {
    $env:NAIWA_REMOTE_TOKEN = $null
    $profileName = if ($Release) {'release'} else {'debug'}
    $target = if ($env:CARGO_TARGET_DIR) {$env:CARGO_TARGET_DIR} else {'src-tauri\target'}
    if (-not $NoBuild) {
        if (-not (Test-Path -LiteralPath 'node_modules\esbuild')) {
            throw 'Frontend dependencies are missing. Restore the locked desktop dependencies first.'
        }
        & npm.cmd run build
        if ($LASTEXITCODE -ne 0) {throw 'Frontend build failed.'}
        $bin = Find-NaiWaRustTools $python
        if ($bin) { $env:PATH = "$bin;$savedPath" }
        $env:TAURI_CONFIG = $null
        $flags = @('--locked','--manifest-path','src-tauri\Cargo.toml')
        if (-not $env:CARGO_BUILD_JOBS -and ((& rustc.exe -vV) -match '^host: .*-windows-gnu$')) {
            $flags += @('--jobs', '1')
        }
        if ($Release) {$flags += '--release'}
        if ($VerifyWebView) {
            $env:NAIWA_PYTHON = $python
            & cargo.exe test @flags --features webview-test native_demo -- --test-threads=1 --nocapture
            if ($LASTEXITCODE -ne 0) { throw 'Native WebView demo check failed.' }
            return
        }
        & cargo.exe build @flags
        if ($LASTEXITCODE -ne 0) {throw 'Native build failed.'}
        $env:PATH = $savedPath
    }
    $app = Resolve-NaiWaFile (Join-Path $target "$profileName\naiwa-phone-desktop.exe")
    if ($RemotePort) { $env:NAIWA_REMOTE_TOKEN = $savedRemote }
    & $app @arguments | Out-Null
    if ($LASTEXITCODE -ne 0) {throw 'NaiWa Phone failed to start or was cancelled.'}
} finally {
    $env:PATH = $savedPath
    $env:TAURI_CONFIG = $savedConfig
    $env:NAIWA_REMOTE_TOKEN = $savedRemote
    $env:NAIWA_PYTHON = $savedPython
    Pop-Location
}
