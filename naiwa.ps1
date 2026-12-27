# SPDX-License-Identifier: Apache-2.0
# Source checkout launcher. Only considers trusted interpreters on the user's PATH
# or the single one explicitly supplied. No PATH edits, launcher registry or installs.
$ErrorActionPreference = 'Stop'
$entry = Join-Path -Path $PSScriptRoot -ChildPath 'run.py'
if ($env:NAIWA_PYTHON) {
    $specified = Get-Item -LiteralPath $env:NAIWA_PYTHON -ErrorAction Stop
    if ($specified.Extension -ne '.exe' -or $specified.PSIsContainer) {
        throw 'NAIWA_PYTHON must point to an existing Python executable.'
    }
    $interpreters = @($specified.FullName)
} else {
    $interpreters = @(Get-Command python.exe -All -CommandType Application -ErrorAction SilentlyContinue |
        Where-Object { $_.Version -ge [version]'3.11.0.0' -and $_.Source -notlike '*\WindowsApps\*' } |
        Select-Object -ExpandProperty Source -Unique)
}
$probe = "import sys,importlib.util as u;sys.exit(0 if sys.version_info >= (3,11) and all(u.find_spec(x) for x in ('PIL','aiohttp','tomlkit')) else 1)"
foreach ($interpreter in $interpreters) {
    & $interpreter -I -B -X utf8 -c $probe
    if ($LASTEXITCODE -eq 0) {
        & $interpreter -I -B -X utf8 $entry @args
        exit $LASTEXITCODE
    }
}
throw 'Python 3.11+ with aiohttp, Pillow and tomlkit required. Check PATH or set NAIWA_PYTHON.'
