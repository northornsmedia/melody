$ErrorActionPreference = "Stop"
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $ProjectDir

Write-Host "==========================================================" -ForegroundColor Cyan
Write-Host "   Melody Portable Distribution Build & Packaging Tool    " -ForegroundColor Cyan
Write-Host "==========================================================" -ForegroundColor Cyan

# 1. Pre-flight test suite check (Rule: Suite green before build)
Write-Host "`n[1/5] Running pre-flight test suite check..." -ForegroundColor Yellow
python -m unittest discover -s tests
if ($LASTEXITCODE -ne 0) {
    Write-Error "Pre-flight unit tests failed! Aborting build."
    exit 1
}
Write-Host "[OK] All unit tests passed cleanly." -ForegroundColor Green

# 2. Build Melody.exe (Voice Assistant, STT, Card UI)
Write-Host "`n[2/5] Building Melody.exe via Melody.spec..." -ForegroundColor Yellow
python -m PyInstaller --noconfirm Melody.spec
if ($LASTEXITCODE -ne 0) {
    Write-Error "Melody.exe build failed with exit code $LASTEXITCODE"
    exit 1
}
Write-Host "[OK] Melody.exe compiled successfully." -ForegroundColor Green

# 3. Build MelodyRemote.exe (Phone Bridge Companion GUI)
Write-Host "`n[3/5] Building MelodyRemote.exe via MelodyRemote.spec..." -ForegroundColor Yellow
python -m PyInstaller --noconfirm MelodyRemote.spec
if ($LASTEXITCODE -ne 0) {
    Write-Error "MelodyRemote.exe build failed with exit code $LASTEXITCODE"
    exit 1
}
Write-Host "[OK] MelodyRemote.exe compiled successfully." -ForegroundColor Green

# 4. Assemble portable distribution folder
Write-Host "`n[4/5] Assembling portable distribution folder..." -ForegroundColor Yellow
$DistFolder = Join-Path $ProjectDir "dist\Melody-portable"
if (Test-Path -LiteralPath $DistFolder) {
    Remove-Item -LiteralPath $DistFolder -Recurse -Force
}
New-Item -ItemType Directory -Path $DistFolder -Force | Out-Null

Copy-Item (Join-Path $ProjectDir "dist\Melody.exe") (Join-Path $DistFolder "Melody.exe") -Force
Copy-Item (Join-Path $ProjectDir "dist\MelodyRemote.exe") (Join-Path $DistFolder "MelodyRemote.exe") -Force

if (Test-Path (Join-Path $ProjectDir "cloudflared.exe")) {
    Copy-Item (Join-Path $ProjectDir "cloudflared.exe") (Join-Path $DistFolder "cloudflared.exe") -Force
}

if (Test-Path (Join-Path $ProjectDir "vocab.json")) {
    Copy-Item (Join-Path $ProjectDir "vocab.json") (Join-Path $DistFolder "vocab.json") -Force
}

# Assemble config.json from builder's local one (or fallback to template)
$SourceConfig = if (Test-Path (Join-Path $ProjectDir "config.json")) {
    Join-Path $ProjectDir "config.json"
} else {
    Join-Path $ProjectDir "config.example.json"
}
Copy-Item $SourceConfig (Join-Path $DistFolder "config.json") -Force

# Copy user-facing README.txt
Copy-Item (Join-Path $ProjectDir "README_DIST.txt") (Join-Path $DistFolder "README.txt") -Force

# 5. Compress into ZIP distribution
Write-Host "`n[5/5] Creating ZIP archive..." -ForegroundColor Yellow
$ZipPath = Join-Path $ProjectDir "dist\Melody-portable.zip"
if (Test-Path -LiteralPath $ZipPath) {
    Remove-Item -LiteralPath $ZipPath -Force
}
Compress-Archive -Path "$DistFolder\*" -DestinationPath $ZipPath -Force

# Refresh Windows Explorer shell icon cache
& python -c "import ctypes; ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, 0, 0)"

# Summary Report
$MelodyExeSize = (Get-Item (Join-Path $DistFolder "Melody.exe")).Length / 1MB
$MelodyRemoteExeSize = (Get-Item (Join-Path $DistFolder "MelodyRemote.exe")).Length / 1MB
$ZipSize = (Get-Item $ZipPath).Length / 1MB

Write-Host "`n==========================================================" -ForegroundColor Green
Write-Host "               BUILD AND PACKAGING COMPLETE               " -ForegroundColor Green
Write-Host "==========================================================" -ForegroundColor Green
Write-Host "Portable Folder : $DistFolder"
Write-Host "ZIP Archive     : $ZipPath"
Write-Host ("Melody.exe Size : {0:N2} MB" -f $MelodyExeSize)
Write-Host ("MelodyRemote.exe: {0:N2} MB" -f $MelodyRemoteExeSize)
Write-Host ("ZIP Package Size: {0:N2} MB" -f $ZipSize)
Write-Host "==========================================================" -ForegroundColor Green
