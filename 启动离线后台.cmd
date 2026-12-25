@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
set "ARK_HOME=%LOCALAPPDATA%\Arknights-Offline"
echo Arknights Offline  ^|  Windows x64
if /i "%~1"=="--client-only" (
  echo 只读检查本机游戏资源。首次运行仅下载 Python，不启动游戏或后台。
) else (
  echo 此入口只启动独立本地服务，不接管官服登录。首次运行需要联网下载依赖和数据表。
)
echo 仅在有权使用相关上游项目和数据时继续。关闭窗口可取消。
if exist "%ARK_HOME%\python312\python.exe" goto run
if /i not "%~1"=="--check" pause
powershell.exe -NoLogo -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; if(-not [Environment]::Is64BitOperatingSystem){throw 'Requires Windows x64'}; $d=$env:ARK_HOME; $dir=Join-Path $d 'python312'; $zip=Join-Path $d 'cache\python.zip'; [IO.Directory]::CreateDirectory((Split-Path $zip)) | Out-Null; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; function Measure-PackageHash { $sha=[Security.Cryptography.SHA256]::Create(); try {return [BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($zip))).Replace('-','')} finally {$sha.Dispose()} }; $hash='4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3'; if(!(Test-Path -LiteralPath $zip) -or (Measure-PackageHash) -ne $hash){(New-Object Net.WebClient).DownloadFile('https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip',$zip)}; if((Measure-PackageHash) -ne $hash){throw 'Python SHA256 mismatch'}; $tmp=Join-Path $d ([Guid]::NewGuid().ToString()); Add-Type -AssemblyName System.IO.Compression.FileSystem; [IO.Compression.ZipFile]::ExtractToDirectory($zip,$tmp); [IO.Directory]::Move($tmp,$dir)"
if errorlevel 1 goto fail
:run
if /i "%~1"=="--client-only" goto inspect
if /i "%~1"=="--check" (
  "%ARK_HOME%\python312\python.exe" -B -X utf8 -u launcher\start.py --check
) else (
  "%ARK_HOME%\python312\python.exe" -B -X utf8 -u launcher\start.py
)
if errorlevel 1 goto fail
popd
exit /b 0
:inspect
"%ARK_HOME%\python312\python.exe" -B -X utf8 -u launcher\start.py --client-only
set "result=%errorlevel%"
popd
exit /b %result%
:fail
echo 启动失败，请查看上方提示。日志保存在 "%ARK_HOME%\logs"，请勿公开私密文件。
if /i not "%~1"=="--check" pause
popd
exit /b 1
