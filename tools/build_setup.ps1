# SPDX-License-Identifier: Apache-2.0
#requires -Version 7.2
using namespace Microsoft.CodeAnalysis
using namespace Microsoft.CodeAnalysis.CSharp
using namespace System.IO
using namespace System.Security.Cryptography
using namespace System.Text

[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Archive,
    [Parameter(Mandatory)][string]$Output
)
$ErrorActionPreference = 'Stop'
if (!$IsWindows -or [Path]::GetExtension($Output) -ne '.exe') { throw 'Expected a Windows EXE' }
# Deterministic emit is specific to a Roslyn build. Use the same PowerShell
# distribution for packaging and audit even when the caller reorders PATH.
$compilerHost = Get-Command pwsh.exe -CommandType Application -All |
    Sort-Object Version, Source -Descending | Select-Object -First 1
if ($compilerHost.Source -ne [Environment]::ProcessPath) {
    & $compilerHost.Source -NoProfile -NonInteractive -File $PSCommandPath -Archive $Archive -Output $Output
    exit $LASTEXITCODE
}
Write-Output "NaiWa Setup | PowerShell $($compilerHost.Version) | Roslyn $([CSharpCompilation].Assembly.GetName().Version)"
$Archive = [Path]::GetFullPath($Archive)
$Output = [Path]::GetFullPath($Output)
$archiveStream = [File]::OpenRead($Archive)
try {
    if ($archiveStream.Length -gt 512MB) { throw 'Archive too large' }
    $hash = [Convert]::ToHexString([SHA256]::HashData($archiveStream))
    $archiveStream.Position = 0
    # The uninstaller only needs a trusted list of paths and original file hashes.
    $entries = [StringBuilder]::new()
    $zip = [Compression.ZipArchive]::new($archiveStream, [Compression.ZipArchiveMode]::Read, $true)
    try {
        foreach ($entry in $zip.Entries) {
            $data = $entry.Open()
            try { $sum = [Convert]::ToHexString([SHA256]::HashData($data)) }
            finally { $data.Dispose() }
            [void]$entries.Append("$sum $($entry.FullName)`n")
        }
    } finally { $zip.Dispose() }
    $files = [Convert]::ToBase64String([Encoding]::UTF8.GetBytes($entries.ToString()))
    $source = [File]::ReadAllText("$PSScriptRoot/setup.cs").ReplaceLineEndings("`n").Replace('__LENGTH__', $archiveStream.Length.ToString([Globalization.CultureInfo]::InvariantCulture)).Replace('__SHA__', $hash).Replace('__FILES__', $files)
    $tree = [CSharpSyntaxTree]::ParseText($source)
    $framework = "$env:WINDIR/Microsoft.NET/Framework64/v4.0.30319"
    [MetadataReference[]]$refs = foreach ($assembly in 'mscorlib','System','System.Core','System.IO.Compression','System.Windows.Forms','Microsoft.CSharp') {
        [MetadataReference]::CreateFromFile("$framework/$assembly.dll")
    }
    $options = [CSharpCompilationOptions]::new([OutputKind]::WindowsApplication).
        WithDeterministic($true).WithPlatform([Platform]::X64).WithOptimizationLevel([OptimizationLevel]::Release)
    $compiler = [CSharpCompilation]::Create('NaiWaSetup', [SyntaxTree[]]@($tree), $refs, $options)
    $binary = [MemoryStream]::new()
    $icon = [File]::OpenRead("$PSScriptRoot/../desktop/src-tauri/icons/icon.ico")
    try {
        # Roslyn's default application manifest requests asInvoker.
        $res = $compiler.CreateDefaultWin32Resources($true, $false, $null, $icon)
        try { $result = $compiler.Emit($binary, $null, $null, $res) }
        finally { $res.Dispose() }
    } finally { $icon.Dispose() }
    if (!$result.Success) { throw ($result.Diagnostics -join "`n") }
    $out = [File]::Open($Output, [FileMode]::CreateNew)
    try {
        $binary.WriteTo($out)
        $archiveStream.Position = 0
        $archiveStream.CopyTo($out)
    } finally { $out.Dispose() }
    Write-Output "NaiWa Setup | payload SHA-256 $hash"
} finally { $archiveStream.Dispose() }
