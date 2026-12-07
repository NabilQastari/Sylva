$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $PSScriptRoot
Set-Location $RootDir

$VenvPython = Join-Path $RootDir ".venv\Scripts\python.exe"
$IconPath = Join-Path $RootDir "assets\icon\sylva.ico"
$SourcePath = Join-Path $RootDir "tools\launcher\SylvaLauncher.cs"
$OutputExe = Join-Path $RootDir "SYLVA.exe"

if (-not (Test-Path $IconPath)) {
    if (Test-Path $VenvPython) {
        & $VenvPython (Join-Path $RootDir "tools\generate_icon.py")
    } else {
        throw "Icon not found at $IconPath and .venv python missing."
    }
}

$CscCandidates = @(
    "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe",
    "$env:WINDIR\Microsoft.NET\Framework\v4.0.30319\csc.exe",
    "$env:WINDIR\Microsoft.NET\Framework64\v3.5\csc.exe"
)
$CscExe = $CscCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $CscExe) {
    throw "C# compiler (csc.exe) not found in .NET Framework."
}

& $CscExe `
    /nologo `
    /target:winexe `
    /optimize+ `
    /platform:anycpu `
    /win32icon:$IconPath `
    /reference:System.Windows.Forms.dll `
    /out:$OutputExe `
    $SourcePath

if ($LASTEXITCODE -ne 0) {
    throw "csc.exe failed with exit code $LASTEXITCODE"
}

Write-Output "Built $OutputExe ($((Get-Item $OutputExe).Length) bytes)"
