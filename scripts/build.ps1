<#
.SYNOPSIS
    打包 Windows 可执行文件（PyInstaller 单文件）。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\build.ps1
    powershell -ExecutionPolicy Bypass -File scripts\build.ps1 -Cli        # 额外打包命令行版
    powershell -ExecutionPolicy Bypass -File scripts\build.ps1 -SkipTest    # 跳过单元测试
#>
param(
    [string]$Python = "",
    [switch]$Cli,
    [switch]$SkipTest,
    [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $Root

if (-not $Python) {
    if (Test-Path ".venv\Scripts\python.exe") {
        $Python = ".venv\Scripts\python.exe"
    } elseif (Get-Command py -ErrorAction SilentlyContinue) {
        $Python = "py"
    } else {
        $Python = "python"
    }
}
Write-Host "[1/5] 使用解释器：$Python"

if (-not $SkipInstall) {
    Write-Host "[2/5] 安装依赖…"
    & $Python -m pip install --disable-pip-version-check -r requirements-dev.txt
}

if (-not $SkipTest) {
    Write-Host "[3/5] 运行核心单元测试…"
    & $Python tests\test_core.py
    if ($LASTEXITCODE -ne 0) { throw "单元测试未通过，已中止打包。" }
}

Write-Host "[4/5] 生成图标…"
& $Python scripts\make_icon.py

Write-Host "[5/5] 开始打包…"
$Icon = Join-Path $Root "build\app.ico"   # 必须用绝对路径：icon 会相对于 specpath 解析
$Common = @(
    "--noconfirm", "--clean", "--onefile",
    "--icon", $Icon,
    "--workpath", "build\pyinstaller",
    "--specpath", "build",
    "--exclude-module", "tkinter",
    "--exclude-module", "pytest",
    "--exclude-module", "matplotlib"
)

& $Python -m PyInstaller @Common --windowed --name "FileKit" --distpath dist run.py
if ($LASTEXITCODE -ne 0) { throw "图形版打包失败。" }

if ($Cli) {
    Write-Host "    打包命令行版…"
    & $Python -m PyInstaller @Common --console --name "filekit" --distpath dist run.py
    if ($LASTEXITCODE -ne 0) { throw "命令行版打包失败。" }
}

Write-Host ""
Get-ChildItem -LiteralPath "dist" | Select-Object Name, @{N = "体积(MB)"; E = { [math]::Round($_.Length / 1MB, 1) } } | Format-Table -AutoSize
Write-Host "打包完成，输出目录：$Root\dist"
