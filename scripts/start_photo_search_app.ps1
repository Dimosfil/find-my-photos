$ErrorActionPreference = 'Stop'

$env:TRANSFORMERS_OFFLINE = '1'
$env:HF_HUB_OFFLINE = '1'

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$workDir = Resolve-Path (Join-Path $scriptDir '..')
$runtimeDir = Join-Path $workDir 'var\photo-index'
$pythonw = Join-Path $runtimeDir '.venv-clip-gpu\Scripts\pythonw.exe'
$python = Join-Path $runtimeDir '.venv-clip-gpu\Scripts\python.exe'
$env:PYTHONPATH = Join-Path $workDir 'src'
$moduleArgs = @('-m', 'find_my_photos.app')

if (Test-Path $pythonw) {
    Start-Process -FilePath $pythonw -ArgumentList $moduleArgs -WorkingDirectory $workDir
} elseif (Test-Path $python) {
    Start-Process -FilePath $python -ArgumentList $moduleArgs -WorkingDirectory $workDir
} else {
    throw "Python environment not found: $python"
}
