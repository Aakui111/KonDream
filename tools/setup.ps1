$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$repo = Join-Path $root "Irodori-TTS"
$python = Join-Path $repo ".venv\Scripts\python.exe"

Push-Location $repo
try {
    uv sync --frozen --extra cu128 --python 3.12
    if ($LASTEXITCODE -ne 0) { throw "uv sync failed with exit code $LASTEXITCODE" }
    & $python -c "import torch, torchaudio; assert torch.cuda.is_available(); assert torch.cuda.is_bf16_supported(); print(f'{torch.__version__} | CUDA {torch.version.cuda} | {torch.cuda.get_device_name(0)} | BF16 available')"
    if ($LASTEXITCODE -ne 0) { throw "CUDA/BF16 preflight failed with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}

python -X utf8 (Join-Path $PSScriptRoot "fetch.py")
if ($LASTEXITCODE -ne 0) { throw "Pinned model download/checksum step failed with exit code $LASTEXITCODE" }
