param(
    [string]$ModelCache = (Join-Path $PSScriptRoot 'model-cache'),
    [switch]$Eruku,
    [switch]$TrOCR,
    [switch]$VerifyVisual,
    [switch]$Mcp,
    [switch]$RenderOnly,
    [switch]$SkipModels
)
$ErrorActionPreference = 'Stop'
if ($RenderOnly -and ($TrOCR -or $VerifyVisual)) { throw '-TrOCR and -VerifyVisual need the full runtime.' }
$ModelCache = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ModelCache)
$inkPy = (& py -3.10 -c 'import sys; print(sys.executable)').Trim()
if ($LASTEXITCODE -ne 0 -or -not $inkPy) { throw 'Install 64-bit CPython 3.10 for Windows.' }
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw 'Install uv and make it available on PATH.' }

function Install-InknoteEnvironment($directory, $lock, $cuda) {
    $venv = Join-Path $PSScriptRoot $directory
    $exe = Join-Path $venv 'Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $exe)) {
        & uv venv --python $inkPy $venv
        if ($LASTEXITCODE -ne 0) { throw "Could not create $directory" }
    }
    $options = @('pip', 'install', '--python', $exe, '-r', (Join-Path $PSScriptRoot $lock))
    if ($cuda) {
        $options += @('--index', 'https://download.pytorch.org/whl/cu132', '--index-strategy', 'unsafe-best-match')
    }
    & uv @options
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed for $directory" }
}

$runtime = if ($RenderOnly) { 'requirements-core.win.lock' } else { 'requirements-fit.win-cu132.lock' }
Install-InknoteEnvironment '.venv' $runtime (-not $RenderOnly)
if ($Eruku) { Install-InknoteEnvironment '.eruku' 'requirements-eruku.win-cu132.lock' $true }
$runtimePython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
if ($Mcp) {
    & uv pip install --python $runtimePython -r (Join-Path $PSScriptRoot 'requirements-mcp.win.lock')
    if ($LASTEXITCODE -ne 0) { throw 'Optional MCP dependency installation failed.' }
}

$wheel = Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot 'dist') -Filter 'inknote-*.whl' -File -ErrorAction SilentlyContinue
if (@($wheel).Count -gt 1) { throw 'Keep one Inknote wheel in dist.' }
$package = if ($wheel) { $wheel.FullName } else { $PSScriptRoot }
& uv pip install --python $runtimePython --no-deps --reinstall-package inknote $package
if ($LASTEXITCODE -ne 0) { throw 'Inknote installation failed.' }

$erukuExe = Join-Path $PSScriptRoot '.eruku/Scripts/python.exe'
$settings = [ordered]@{
    model_cache = $ModelCache
    eruku_python = if (Test-Path -LiteralPath $erukuExe) { $erukuExe } else { $null }
}
$configPath = Join-Path $PSScriptRoot 'inknote.local.json'
[IO.File]::WriteAllText("$configPath.tmp", ($settings | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
Move-Item -Force -LiteralPath "$configPath.tmp" -Destination $configPath

if (-not $SkipModels) {
    $downloadArgs = @((Join-Path $PSScriptRoot 'fetch_models.py'), '--cache', $ModelCache, '--group', 'pengpt')
    if ($RenderOnly) { $downloadArgs += @('--light-pen') }
    else { $downloadArgs += @('--group', 'printmask') }
    if ($Eruku) { $downloadArgs += @('--group', 'eruku') }
    if ($TrOCR) { $downloadArgs += @('--group', 'trocr') }
    if ($VerifyVisual) { $downloadArgs += @('--group', 'printmask-vlm') }
    & $runtimePython @downloadArgs
    if ($LASTEXITCODE -ne 0) { throw 'A pinned model asset could not be fetched or verified.' }
}

& uv pip check --python $runtimePython
if ($LASTEXITCODE -ne 0) { throw 'The installed runtime has inconsistent dependencies.' }
Write-Output "Inknote ready. Launcher at $(Join-Path $PSScriptRoot 'inknote.cmd')"
