# Build Sogno.exe with Nuitka (standalone folder) and zip it.
# Usage, from the repository root with the virtual environment active:
#   pip install -r requirements.txt nuitka
#   powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
param(
    [string]$Version = "0.1.0",
    [string]$OutDir = "build"
)

$ErrorActionPreference = "Stop"

python -m nuitka `
    --standalone `
    --assume-yes-for-downloads `
    --msvc=latest `
    --enable-plugin=pyside6 `
    --windows-console-mode=disable `
    --windows-icon-from-ico=app/gui/assets/sogno.ico `
    --include-package=app `
    --include-package=keyring.backends `
    --include-data-dir=app/prompts=app/prompts `
    --include-data-files=app/gui/assets/sogno.ico=app/gui/assets/sogno.ico `
    --include-distribution-metadata=keyring `
    --nofollow-import-to=PySide6.QtWebEngineCore `
    --nofollow-import-to=PySide6.QtWebEngineWidgets `
    --nofollow-import-to=PySide6.QtPdf `
    --nofollow-import-to=tkinter `
    --nofollow-import-to=pytest `
    --python-flag=no_docstrings `
    --product-name=Sogno `
    --file-description="Sogno" `
    --product-version=$Version `
    --file-version=$Version `
    --output-filename=Sogno.exe `
    --output-dir=$OutDir `
    sogno.pyw

$dist = Join-Path $OutDir "sogno.dist"
$target = Join-Path $OutDir "Sogno"
if (Test-Path $target) { Remove-Item -Recurse -Force $target }
Move-Item $dist $target
Copy-Item scripts\LEGGIMI.txt (Join-Path $target "LEGGIMI.txt")

$zip = Join-Path $OutDir "Sogno-$Version-windows.zip"
if (Test-Path $zip) { Remove-Item -Force $zip }
Compress-Archive -Path $target -DestinationPath $zip
Get-FileHash $zip -Algorithm SHA256 | Format-List
