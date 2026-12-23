$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$run = Join-Path $root 'outputs\fubuki_round2'
$resume = Join-Path $root 'outputs\fubuki_round1\checkpoint_final'
$data = Join-Path $root 'datasets\fubuki_round1'
if (Test-Path -LiteralPath $run) { throw "Preserving existing run in $run" }

# The loader state uses the original manifest row order, split seed and batch size.
$summary = Get-Content -LiteralPath (Join-Path $data 'summary.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$manifest = Join-Path $data 'manifest.jsonl'
$config = Join-Path $data 'train.yaml'
if ((Get-FileHash -LiteralPath $manifest).Hash -ne $summary.manifest_sha256 -or
    (Get-FileHash -LiteralPath $config).Hash -ne $summary.config_sha256) {
    throw 'Round-one manifest or config changed. Verify the saved loader state before resuming.'
}
$adapter = Join-Path $resume 'adapter_model.safetensors'
$state = Join-Path $resume 'trainer_state.pt'
if ((Get-FileHash -LiteralPath $adapter).Hash -ne '883ac12e986f922525cebba59259d3f285d88bb966e28bbf7d666a21c2eb62ac' -or
    (Get-FileHash -LiteralPath $state).Hash -ne '1cffdb763852fbb74a345a8a13484ef27e536b3841a83db9198492bc16158460') {
    throw "Unexpected step-50 checkpoint in $resume"
}
$env:HF_HUB_OFFLINE = '1'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
$env:WANDB_MODE = 'disabled'
$env:UV_OFFLINE = '1'
$env:PYTHONUTF8 = '1'
$env:OMP_NUM_THREADS = '4'
$env:CUDA_VISIBLE_DEVICES = '0'
$free = nvidia-smi -i 0 --query-gpu=memory.free --format=csv,noheader,nounits
if ($LASTEXITCODE -ne 0 -or [int]$free -lt 6800) { throw "Insufficient free CUDA memory ($free MiB)." }
New-Item -ItemType Directory -Path $run | Out-Null
Push-Location -LiteralPath (Join-Path $root 'Irodori-TTS')
try {
    # max_steps is cumulative. Another pass over 100 rows at effective batch 2 adds 50.
    uv run --no-sync python -X utf8 -u train.py --device cuda `
        --config $config --manifest $manifest --resume $resume --max-steps 100 `
        --output-dir $run --no-wandb --no-progress 2>&1 |
        Tee-Object -FilePath (Join-Path $run 'train.log') |
        Where-Object { $_ -notmatch '^sampling=' }
    if ($LASTEXITCODE -ne 0) { throw "Irodori trainer exited $LASTEXITCODE" }
    foreach ($name in 'adapter_model.safetensors','trainer_state.pt','adapter_config.json') {
        if (-not (Test-Path -LiteralPath (Join-Path $run "checkpoint_final\$name"))) {
            throw "Missing final file $name"
        }
    }
} finally { Pop-Location }
