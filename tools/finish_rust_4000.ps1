$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
Set-Location $root
$env:UV_CACHE_DIR="$root\.uv-cache"
$env:HF_HUB_OFFLINE='1'
$env:PYTHONUTF8='1'
$env:OMP_NUM_THREADS='4'
$env:WANDB_MODE='disabled'
$run="$root\outputs\fubuki_rust_lora_4000"
if(!(Select-String -LiteralPath "$run/train.log" -SimpleMatch "Training finished at step=4000." -Quiet)){throw 'Training incomplete'}
Set-Location Irodori-TTS
uv run --offline --no-sync python -u ../tools/compare_rust_4000.py validate
if($LASTEXITCODE){throw 'Validation failed'}
foreach ($n in 3500,4000){
 $path="$root\outputs\fubuki_rust_lora_${n}_merged\Irodori-TTS-v5-Small\model.safetensors"
 if(Test-Path $path){throw "Already exists $path"}
 uv run --offline --no-sync python -u convert_checkpoint_to_safetensors.py "$run/checkpoint_000$n" --base-checkpoint ../models/Irodori-TTS-v5-Small/model.safetensors --output $path
 if($LASTEXITCODE){throw "Export failed $n"}
}
Set-Location $root
.petservice/Scripts/python.exe -X utf8 -u tools/compare_rust_4000.py generate
if($LASTEXITCODE){throw 'Rust synthesis failed'}
.prepare/Scripts/python.exe -X utf8 -u -m pet_voice.transcribe rust_3000_3500_4000 --device cuda --model medium
if($LASTEXITCODE){throw 'ASR failed'}

