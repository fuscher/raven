param([string]$Iscc = $env:ISCC)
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

if (!$Iscc) {
    $Iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, "$env:LOCALAPPDATA\Programs")) {
        foreach ($major in 7,6) {
            $candidate = Join-Path $base "Inno Setup $major\ISCC.exe"
            if (!$Iscc -and (Test-Path -LiteralPath $candidate)) { $Iscc = $candidate }
        }
    }
}
if (!$Iscc) { throw "请通过 -Iscc 指定 Inno Setup 编译器路径" }
cargo test --locked --manifest-path native-launcher/Cargo.toml
if ($LASTEXITCODE -ne 0) { throw "Rust tests failed" }
cargo build --release --locked --manifest-path native-launcher/Cargo.toml
if ($LASTEXITCODE -ne 0) { throw "Launcher build failed" }
$env:QT_QPA_PLATFORM = "offscreen"
& $python scripts/prepare_licenses.py
if ($LASTEXITCODE -ne 0) { throw 'License preparation failed' }

& $python -m unittest discover -s tests
if ($LASTEXITCODE -ne 0) { throw "测试失败，中止构建" }

& $python -m PyInstaller --noconfirm --clean --distpath dist/Hunt --workpath build/Hunt packaging/raven.spec -- --hunt-only
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 构建失败" }

Copy-Item -LiteralPath "packaging/启动帮助.txt" -Destination "dist/Hunt/RAVEN/"
$unexpected = Get-ChildItem -LiteralPath "dist/Hunt/RAVEN" -File -Recurse |
    Where-Object { $_.Extension -eq ".dll" -and $_.VersionInfo.CompanyName -like "Microsoft*" }
if ($unexpected) { throw "发现未核对的 Microsoft DLL：$($unexpected.FullName -join ', ')" }

& $python scripts/hunt_release.py --inventory dist/Hunt/RAVEN
if ($LASTEXITCODE -ne 0) { throw "Inventory failed" }
& $python scripts/hunt_release.py --distribute dist/Hunt/RAVEN $Iscc
if ($LASTEXITCODE -ne 0) { throw "Distribution failed" }
$zip = "dist/RAVEN-$version-Package.zip"
$portable = "dist/RAVEN-$version-Portable.zip"
$setup = "dist/RAVEN-$version-Setup.exe"
$sourceZip = "dist/RAVEN-$version-Hunt-source.zip"
& $python scripts/hunt_release.py --source $sourceZip
if ($LASTEXITCODE -ne 0) { throw "Source archive failed" }
Get-FileHash -LiteralPath $zip, $portable, $setup, $sourceZip, "dist/RAVEN-Qt-6.12.1-sources.zip" -Algorithm SHA256 |
    ForEach-Object { "$($_.Hash)  $(Split-Path -Leaf $_.Path)" } |
    Set-Content -LiteralPath "dist/Hunt-SHA256SUMS.txt" -Encoding ascii
Write-Host "构建完成: $zip + $portable + $setup + $sourceZip + dist/RAVEN-Qt-6.12.1-sources.zip"
