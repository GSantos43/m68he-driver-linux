$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
Set-Location $project

if (-not (Test-Path .venv\Scripts\python.exe)) {
    py -m venv .venv
}
$python = Join-Path $project '.venv\Scripts\python.exe'
& $python -m pip install --upgrade pip
& $python -m pip install . pyinstaller
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$iconPath = Join-Path $project 'packaging\m68he-control.ico'
$pyiArgs = @(
    '-m', 'PyInstaller',
    '--noconfirm',
    '--clean',
    '--onedir',
    '--windowed',
    '--collect-data', 'm68he',
    '--hidden-import', 'PIL.ImageSequence',
    '--name', 'M68HE-Control'
)
if (Test-Path $iconPath) {
    $pyiArgs += @('--icon', $iconPath)
}
$pyiArgs += 'launcher.py'

& $python @pyiArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$isccCandidates = @(
    (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'),
    'C:\Program Files (x86)\Inno Setup 6\ISCC.exe',
    'C:\Program Files\Inno Setup 6\ISCC.exe'
)
$iscc = $isccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    throw 'Inno Setup 6 nao encontrado. Instale JRSoftware.InnoSetup pelo winget.'
}
& $iscc 'packaging\windows-installer.iss'
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host 'Instalador gerado (sem assinatura digital): dist\M68HE-Control-Setup.exe'
