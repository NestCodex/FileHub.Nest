$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$AppName = "FileHub.Nest"
$Here    = if ($env:FHN_DIR) { $env:FHN_DIR.TrimEnd('\') } else { $PSScriptRoot }
$Build   = Join-Path $Here "build_tmp"
$VenvDir = Join-Path $Build "venv"
$vpy     = Join-Path $VenvDir "Scripts\python.exe"
$dist    = Join-Path $Build "dist"
$work    = Join-Path $Build "work"
$icon    = Join-Path $Here "FileHub.Nest.ico"
$verFile = Join-Path $Here "version_info.txt"

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Has($cmd)   { [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }

function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
}

# Возвращает $true, если winget есть и установка прошла успешно
function Try-Winget($id) {
    if (-not (Has "winget")) { return $false }
    winget install -e --id $id --silent --accept-package-agreements --accept-source-agreements | Out-Host
    Refresh-Path
    return ($LASTEXITCODE -eq 0)
}

function Get-Python {
    Refresh-Path
    foreach ($p in @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
                     "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe")) {
        if (Test-Path $p) { return $p }
    }
    if (Has "python") {
        $v = & python -c "import sys; print(sys.version_info[0]*100 + sys.version_info[1])" 2>$null
        if ($v -and [int]$v -ge 310) { return (Get-Command python).Source }
    }
    return $null
}

function Install-Python {
    if (Try-Winget "Python.Python.3.12") { return }
    Write-Host "winget недоступен, скачиваю Python с python.org..."
    $exe = Join-Path $env:TEMP "python-3.12-setup.exe"
    Invoke-WebRequest "https://www.python.org/ftp/python/3.12.7/python-3.12.7-amd64.exe" -OutFile $exe -UseBasicParsing
    Start-Process $exe -ArgumentList "/quiet InstallAllUsers=0 PrependPath=1 Include_test=0" -Wait
    Refresh-Path
}

function Build-Exe($name, $script, $extra) {
    $src = Join-Path $Here $script
    & $vpy -m PyInstaller --onefile --noconsole --clean --name $name `
        --icon $icon --version-file $verFile `
        --distpath $dist --workpath $work --specpath $Build `
        @extra $src | Out-Host
    $out = Join-Path $dist "$name.exe"
    if (-not (Test-Path $out)) { throw "Сборка $name не удалась" }
    return $out
}

Write-Host "Сборка $AppName" -ForegroundColor Green

# 1. Python
Step "Python"
$py = Get-Python
if (-not $py) {
    Install-Python
    $py = Get-Python
    if (-not $py) { throw "Python не найден после установки. Закройте окно и запустите install.bat снова." }
}
Write-Host "Python: $py"

# 2. Окружение для сборки (только для вас, у получателей Python не нужен)
Step "Окружение и библиотеки"
New-Item -ItemType Directory -Force $Build | Out-Null
if (-not (Test-Path $vpy)) { & $py -m venv $VenvDir }
& $vpy -m pip install --upgrade pip | Out-Host
& $vpy -m pip install -r (Join-Path $Here "requirements.txt") pyinstaller | Out-Host

# 3. Программа
Step "Сборка программы"
$appExe = Build-Exe $AppName "filehub_nest.py" @("--hidden-import", "pystray._win32", "--add-data", "$icon;.")

# 4. Ссылка, по которой лёгкий установщик скачает программу
$urlFile = Join-Path $Here "payload_url.txt"
$url = ""
if (Test-Path $urlFile) { $url = ("" + (Get-Content $urlFile -Encoding UTF8 -TotalCount 1)).Trim() }
if (-not $url) {
    Write-Host ""
    Write-Host "Лёгкий установщик (около 10 МБ) сам скачает программу и всё нужное." -ForegroundColor Yellow
    Write-Host "Для этого загрузите FileHub.Nest.exe на GitHub (Releases) и вставьте прямую ссылку, например:"
    Write-Host "https://github.com/ВАШ_НИК/FileHub.Nest/releases/latest/download/FileHub.Nest.exe"
    $url = ("" + (Read-Host "Ссылка (Enter - собрать полный установщик без ссылки)")).Trim()
    if ($url) { [IO.File]::WriteAllText($urlFile, $url, (New-Object Text.UTF8Encoding($false))) }
}

$out = Join-Path $Here "$AppName-Setup.exe"
if ($url) {
    # Лёгкий режим: в установщике только ссылка, программа скачивается при установке
    Step "Сборка лёгкого установщика"
    $setupExe = Build-Exe "$AppName-Setup" "setup_nest.py" @("--add-data", "$urlFile;.", "--add-data", "$icon;.")
    Copy-Item $appExe (Join-Path $Here "$AppName.exe") -Force
} else {
    # Полный режим: программа и деинсталлятор вшиты внутрь одного файла
    Step "Сборка деинсталлятора"
    $unExe = Build-Exe "uninstall" "setup_nest.py" @()
    Step "Сборка установщика"
    $setupExe = Build-Exe "$AppName-Setup" "setup_nest.py" @("--add-binary", "$appExe;.", "--add-binary", "$unExe;.", "--add-data", "$icon;.")
}
Copy-Item $setupExe $out -Force
Remove-Item $Build -Recurse -Force -ErrorAction SilentlyContinue

Write-Host "`nГотово! Установщик для отправки: $out" -ForegroundColor Green
if ($url) {
    Write-Host "Загрузите файл $AppName.exe (он лежит рядом) на ту ссылку, которую вы указали:" -ForegroundColor Green
    Write-Host $url
    Write-Host "Затем отправляйте людям только $AppName-Setup.exe: он скачает программу сам." -ForegroundColor Green
} else {
    Write-Host "Запустите его, чтобы установить программу. После установки: Ctrl+Shift+X открывает окно." -ForegroundColor Green
}
