# Прогон Takeout через GPTH Neo с нашими настройками (режим альбомов duplicate-copy,
# EXIF-даты/GPS пишутся по умолчанию). Инструменты ставит setup.ps1.
#
#   .\run-gpth.ps1 D:\Downloads\Takeout                  # папка с zip'ами Takeout ИЛИ уже распакованная
#   .\run-gpth.ps1 D:\Downloads\Takeout -Output D:\photo-work\takeout
#   .\run-gpth.ps1 D:\Downloads\Takeout --no-resume      # лишние аргументы уходят в gpth как есть
#
# По умолчанию результат кладётся в paths.takeout из config.yaml.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$TakeoutDir,
    [string]$Output,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$GpthArgs
)

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
if (-not $GpthArgs) { $GpthArgs = @() }

$GpthExe = Join-Path $Root 'tools\gpth\gpth.exe'
if (-not (Test-Path $GpthExe)) { throw "Нет $GpthExe — сначала запустите setup.ps1" }
if (-not (Test-Path $TakeoutDir)) { throw "Не найдена входная папка: $TakeoutDir" }

if (-not $Output) {
    $VenvPy = Join-Path $Root '.venv\Scripts\python.exe'
    if (-not (Test-Path $VenvPy)) { throw 'Нет .venv (запустите setup.ps1) — или укажите -Output явно' }
    $Output = & $VenvPy -c "import yaml; print(yaml.safe_load(open(r'$(Join-Path $Root 'config.yaml')', encoding='utf-8'))['paths']['takeout'])"
    if ($LASTEXITCODE -ne 0 -or -not $Output) { throw 'Не смог прочитать paths.takeout из config.yaml — укажите -Output явно' }
}
New-Item -ItemType Directory -Force -Path $Output | Out-Null

Write-Host "gpth: $TakeoutDir -> $Output (albums=duplicate-copy)" -ForegroundColor Cyan
& $GpthExe --input $TakeoutDir --output $Output --albums duplicate-copy @GpthArgs
if ($LASTEXITCODE -ne 0) { throw "gpth завершился с кодом $LASTEXITCODE" }

Write-Host "`nГотово. Дальше: python -m gpc catalog takeout" -ForegroundColor Green
