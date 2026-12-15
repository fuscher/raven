# 构建 Windows 发行包：运行测试 -> PyInstaller 打包 -> 压缩为 zip
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$init = Get-Content -Raw "raven/__init__.py"
if ($init -notmatch '__version__\s*=\s*"([^"]+)"') {
    throw "无法从 raven/__init__.py 读取版本号"
}
$version = $Matches[1]
$python = Join-Path $root ".venv/Scripts/python.exe"

& $python -m unittest discover -s tests
if ($LASTEXITCODE -ne 0) { throw "测试失败，中止构建" }

& $python -m PyInstaller --noconfirm --clean packaging/raven.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 构建失败" }

$zip = "dist/RAVEN-$version-win64.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path "dist/RAVEN" -DestinationPath $zip -CompressionLevel Optimal
Write-Host "构建完成: $zip"
