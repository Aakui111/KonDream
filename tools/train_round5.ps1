$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$run = Join-Path $root 'outputs\fubuki_round5'
$resume = Join-Path $root 'outputs\fubuki_round4\checkpoint_final'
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
if ((Get-FileHash -LiteralPath $adapter).Hash -ne '7eb36d7e321b3e96229eed423dc54b23e1020f1582c437d74aef2af0bc614660' -or
    (Get-FileHash -LiteralPath $state).Hash -ne 'e66f3f1958174b8c9343cb06ed62c3628170b7835a40e975e764d0794e48a2e5') {
    throw "Unexpected step-1000 checkpoint in $resume"
}
$env:HF_HUB_OFFLINE = '1'
$env:HF_HUB_DISABLE_TELEMETRY = '1'
$env:WANDB_MODE = 'disabled'
$env:UV_CACHE_DIR = Join-Path $root '.uv-cache'
$env:UV_OFFLINE = '1'
$env:PYTHONUTF8 = '1'
$env:OMP_NUM_THREADS = '4'
$env:CUDA_VISIBLE_DEVICES = '0'
$free = nvidia-smi -i 0 --query-gpu=memory.free --format=csv,noheader,nounits
if ($LASTEXITCODE -ne 0 -or [int]$free -lt 6800) { throw "Insufficient free CUDA memory ($free MiB)." }
New-Item -ItemType Directory -Path $run | Out-Null
Push-Location -LiteralPath (Join-Path $root 'Irodori-TTS')
try {
    # max_steps is cumulative. Twenty more passes over 100 rows at effective batch 2 take step 1000 to 2000.
    uv run --no-sync python -X utf8 -u train.py --device cuda `
        --config $config --manifest $manifest --resume $resume --max-steps 2000 `
        --output-dir $run --no-wandb --no-progress 2>&1 |
        Tee-Object -FilePath (Join-Path $run 'train.log') |
        Where-Object { $_ -notmatch '^sampling=' -and ($_ -notmatch '^step=' -or $_ -match '^step=(1001|\d+00) ') }
    if ($LASTEXITCODE -ne 0) { throw "Irodori trainer exited $LASTEXITCODE" }
    $log = Join-Path $run 'train.log'
    if (-not (Select-String -LiteralPath $log -Pattern '^Resumed from step=1000$' -Quiet) -or
        -not (Select-String -LiteralPath $log -Pattern '^Training finished at step=2000\.$' -Quiet)) {
        throw 'Training did not report the expected step range. Check train.log.'
    }
    foreach ($name in 'adapter_model.safetensors','trainer_state.pt','adapter_config.json') {
        if (-not (Test-Path -LiteralPath (Join-Path $run "checkpoint_final\$name"))) {
            throw "Missing final file $name"
        }
    }
} finally { Pop-Location }
