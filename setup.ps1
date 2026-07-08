# Однокнопочная установка на Windows: venv + зависимости + gpth.exe + exiftool + rclone.
#
#   powershell -ExecutionPolicy Bypass -File setup.ps1          # базовая установка
#   powershell -ExecutionPolicy Bypass -File setup.ps1 -Clip    # + torch с CUDA для `gpc clip`
#   powershell -ExecutionPolicy Bypass -File setup.ps1 -Force   # перекачать инструменты заново
#
# Скрипт идемпотентен: уже скачанное/установленное пропускается.
[CmdletBinding()]
param(
    [switch]$Clip,   # поставить torch + open_clip_torch с CUDA (нужно ~3 ГБ, качается с pytorch.org)
    [switch]$Force   # перекачать gpth/exiftool/rclone, даже если они уже лежат в tools\
)

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# --- закреплённые версии -----------------------------------------------------
$GpthVersion     = '6.1.6'
$ExiftoolVersion = '13.59'
$GpthUrl     = "https://github.com/Xentraxx/GooglePhotosTakeoutHelper_Neo/releases/download/v$GpthVersion/gpth_neo-$GpthVersion-release-windows-x64.exe"
$ExiftoolUrl = "https://downloads.sourceforge.net/project/exiftool/exiftool-${ExiftoolVersion}_64.zip"
$RcloneUrl   = 'https://downloads.rclone.org/rclone-current-windows-amd64.zip'
$TorchIndex  = 'https://download.pytorch.org/whl/cu126'   # CUDA 12.6: Ampere (3080) и новее

$Root     = $PSScriptRoot
$ToolsDir = Join-Path $Root 'tools'
$GpthDir  = Join-Path $ToolsDir 'gpth'
$RcloneDir = Join-Path $ToolsDir 'rclone'

function Step($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }

function Download($url, $dest) {
    Write-Host "   качаю $url"
    Invoke-WebRequest -Uri $url -OutFile $dest -MaximumRedirection 10 -UseBasicParsing
    if ((Get-Item $dest).Length -lt 1MB) { throw "Подозрительно маленький файл: $dest (скачалась HTML-страница вместо бинарника?)" }
    Unblock-File $dest   # снять mark-of-the-web, чтобы SmartScreen не блокировал запуск
}

# --- 1. Python + venv --------------------------------------------------------
Step 'Python и виртуальное окружение'
$python = $null
foreach ($cand in @('py -3', 'python')) {
    try {
        $v = (Invoke-Expression "$cand --version 2>&1") -join ' '
        if ($v -match 'Python 3\.(\d+)' -and [int]$Matches[1] -ge 10) { $python = $cand; break }
    } catch {}
}
if (-not $python) { throw 'Не найден Python 3.10+. Поставьте с python.org (галочка "Add to PATH") и перезапустите setup.ps1.' }
Write-Host "   найден: $python ($v)"

$VenvPy = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path $VenvPy)) {
    Invoke-Expression "$python -m venv `"$(Join-Path $Root '.venv')`""
    Write-Host '   создано .venv'
} else { Write-Host '   .venv уже есть' }

& $VenvPy -m pip install --upgrade pip --quiet
& $VenvPy -m pip install -r (Join-Path $Root 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'pip install -r requirements.txt завершился с ошибкой' }

# --- 2. torch + CUDA (опционально) -------------------------------------------
if ($Clip) {
    Step 'torch + open_clip_torch с CUDA (для `gpc clip` на видеокарте)'
    & $VenvPy -m pip install torch --index-url $TorchIndex
    if ($LASTEXITCODE -ne 0) { throw 'Установка torch не удалась' }
    & $VenvPy -m pip install open_clip_torch
    if ($LASTEXITCODE -ne 0) { throw 'Установка open_clip_torch не удалась' }
    $gpu = & $VenvPy -c "import torch; print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CUDA НЕ ВИДНА - обновите драйвер NVIDIA')"
    Write-Host "   GPU: $gpu"
}

# --- 3. GPTH Neo + exiftool ---------------------------------------------------
Step "GPTH Neo v$GpthVersion + exiftool $ExiftoolVersion"
New-Item -ItemType Directory -Force -Path $GpthDir | Out-Null
$GpthExe = Join-Path $GpthDir 'gpth.exe'
if ($Force -or -not (Test-Path $GpthExe)) {
    Download $GpthUrl $GpthExe
} else { Write-Host '   gpth.exe уже есть' }

$ExifExe = Join-Path $GpthDir 'exiftool.exe'
if ($Force -or -not (Test-Path $ExifExe)) {
    $zip = Join-Path $env:TEMP "exiftool-$ExiftoolVersion.zip"
    $tmp = Join-Path $env:TEMP "exiftool-$ExiftoolVersion-unpacked"
    Download $ExiftoolUrl $zip
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $tmp
    # в архиве: exiftool-NN.NN_64\exiftool(-k).exe + exiftool_files\
    $inner = Get-ChildItem $tmp -Directory | Select-Object -First 1
    Copy-Item (Join-Path $inner.FullName 'exiftool(-k).exe') $ExifExe -Force
    $filesDst = Join-Path $GpthDir 'exiftool_files'
    if (Test-Path $filesDst) { Remove-Item $filesDst -Recurse -Force }
    Copy-Item (Join-Path $inner.FullName 'exiftool_files') $filesDst -Recurse
    Get-ChildItem $GpthDir -Recurse -File | Unblock-File
    Remove-Item $zip, $tmp -Recurse -Force
} else { Write-Host '   exiftool.exe уже есть' }

# --- 4. rclone -----------------------------------------------------------------
Step 'rclone'
New-Item -ItemType Directory -Force -Path $RcloneDir | Out-Null
$RcloneExe = Join-Path $RcloneDir 'rclone.exe'
if ($Force -or -not (Test-Path $RcloneExe)) {
    $zip = Join-Path $env:TEMP 'rclone.zip'
    $tmp = Join-Path $env:TEMP 'rclone-unpacked'
    Download $RcloneUrl $zip
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive -Path $zip -DestinationPath $tmp
    $exe = Get-ChildItem $tmp -Recurse -Filter 'rclone.exe' | Select-Object -First 1
    Copy-Item $exe.FullName $RcloneExe -Force
    Unblock-File $RcloneExe
    Remove-Item $zip, $tmp -Recurse -Force
} else { Write-Host '   rclone.exe уже есть' }

# --- 5. config.yaml -------------------------------------------------------------
Step 'config.yaml'
$Config = Join-Path $Root 'config.yaml'
if (-not (Test-Path $Config)) {
    Copy-Item (Join-Path $Root 'config.example.yaml') $Config
    Write-Host '   создан из config.example.yaml — поправьте пути под свою машину!'
} else { Write-Host '   уже есть, не трогаю' }

# --- итог ------------------------------------------------------------------------
Write-Host @"

Готово. Дальше:
  1. Поправить пути в config.yaml
  2. Прогнать Takeout:   .\run-gpth.ps1 D:\Downloads\Takeout   (zip'ы можно не распаковывать)
  3. Активировать venv:  .venv\Scripts\activate
  4. Пайплайн:           python -m gpc catalog archive   (и далее по README)

rclone лежит в tools\rclone\rclone.exe (настройка: tools\rclone\rclone.exe config)
"@ -ForegroundColor Green
