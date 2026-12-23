$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$run = Join-Path $root 'outputs\fubuki_round1'
$data = Join-Path $root 'datasets\fubuki_round1'
if (Test-Path -LiteralPath $run) { throw "Preserving existing run in $run" }
$summary = Get-Content -LiteralPath (Join-Path $data 'summary.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ((Get-FileHash -LiteralPath (Join-Path $data 'manifest.jsonl')).Hash -ne $summary.manifest_sha256 -or (Get-FileHash -LiteralPath (Join-Path $data 'train.yaml')).Hash -ne $summary.config_sha256) { throw 'The pilot data or config changed' }
$env:HF_HUB_OFFLINE='1'
$env:HF_HUB_DISABLE_TELEMETRY='1'
$env:WANDB_MODE='disabled'
$env:UV_OFFLINE='1'
$env:PYTHONUTF8='1'
$env:OMP_NUM_THREADS='4'
$env:CUDA_VISIBLE_DEVICES='0'
New-Item -ItemType Directory -Path $run | Out-Null
Push-Location -LiteralPath (Join-Path $root 'Irodori-TTS')
try {
    uv run --no-sync python -X utf8 -u train.py --device cuda `
      --config (Join-Path $data 'train.yaml') --manifest (Join-Path $data 'manifest.jsonl') `
      --init-checkpoint (Join-Path $root 'models\Irodori-TTS-v5-Small\model.safetensors') `
      --output-dir $run --no-wandb --no-progress 2>&1 | Tee-Object -FilePath (Join-Path $run 'train.log') | Where-Object { $_ -notmatch '^sampling=' }
    if ($LASTEXITCODE -ne 0) { throw "Irodori trainer exited $LASTEXITCODE" }
    if (-not (Test-Path -LiteralPath (Join-Path $run 'checkpoint_final\adapter_model.safetensors'))) { throw 'Missing final adapter' }
} finally { Pop-Location }
