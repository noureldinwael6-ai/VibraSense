param([string]$Python='python',[string]$Wheels='', [string]$Research='')
$ErrorActionPreference='Stop'
$root=(Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
Push-Location $root
try {
    & $Python -c "import sys,struct; assert sys.version_info[:2]==(3,12) and struct.calcsize('P')==8 and sys.platform=='win32'"
    if ($LASTEXITCODE) { throw 'Select Windows CPython 3.12 x64 with -Python.' }
    $work=Join-Path $root ('.work\build-'+[guid]::NewGuid().ToString('N').Substring(0,8))
    & $Python -m venv "$work\builder"
    if ($LASTEXITCODE) { throw 'Could not create the isolated environment.' }
    $py="$work\builder\Scripts\python.exe"
    $options=@()
    if ($Wheels) { $options=@('--no-index','--find-links',$Wheels) }
    & $py -m pip install --only-binary=:all: --require-hashes --no-compile -r tools/m7/windows.lock @options
    if ($LASTEXITCODE) { throw 'Dependency installation failed. Check Python version, space and wheel source.' }
    $env:PYTHONUTF8='1'
    $env:PYTHONDONTWRITEBYTECODE='1'
    $env:OPENBLAS_NUM_THREADS='1'
    $env:VIBRASENSE_DATA_DIR="$work\build-profile"
    $env:NUMBA_CACHE_DIR="$work\numba"
    $env:PYINSTALLER_CONFIG_DIR="$work\config"
    & $py -B -m PyInstaller --distpath "$work\dist" --workpath "$work\pyi" tools/m7/VibraSense.spec
    if ($LASTEXITCODE) { throw 'PyInstaller failed.' }
    $dest="$work\dist\Windows"
    $bankOptions=@()
    if ($Research) {
        $bankOptions=@('--research',$Research)
    } elseif (Test-Path -LiteralPath 'Windows\research\import-manifest.json') {
        $bankOptions=@('--research',(Resolve-Path 'Windows\research').Path)
    }
    & $py -B tools/m7/assets.py $dest @bankOptions
    if ($LASTEXITCODE) { throw 'Model and license staging failed.' }
    Write-Host "Built $dest. Qualify the extracted package before distribution."
} finally { Pop-Location }
