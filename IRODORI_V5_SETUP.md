# Irodori-TTS v5 training setup

The reusable v5 training stack is staged in this workspace. The training and audio preparation run locally on the RTX 5060 Laptop (8 GB VRAM). I have not started training or processed any of the existing voice files.

## Components

- Upstream repository: `Irodori-TTS`, v5 `main`, pinned locally at commit `671c62b078acc6477662488d12da8e5814029e45`.
- Runtime: Python 3.12, PyTorch `2.10.0+cu128`, BF16-capable CUDA. The installed packages passed `uv pip check`.
- Base: `models/Irodori-TTS-v5-Small/model.safetensors`, pinned upstream revision `4d96f8a7c51ae62c70b89ee34b735e521eb074c6` and SHA-256 checked after download.
- Japanese codec: `models/DACVAE/weights.pth`, pinned upstream revision `47376ee24834d7a05a48ebabfe3cde29b3c5e214` and SHA-256 verified. Its local CUDA encoder produced finite 32-dimensional latents at 25 frames per second.
- The base model tokenizer is kept beside `model.safetensors`, as the trainer expects.

## Finish or verify downloads

From PowerShell in this workspace, run `tools\setup.ps1`. The script syncs the locked CUDA environment and retrieves the pinned model files with resumable 64 MiB ranges and final checksum verification. Existing unrelated `.part` files are preserved.

To check the model files without downloading anything:

```powershell
python .\tools\fetch.py --check
```

## Training data handoff

Irodori's trainer reads a JSONL manifest plus one DACVAE latent tensor per utterance. Each latent is a `.pt` tensor of shape `[frames, 32]`; the manifest's `num_frames` must match. Paths to latent files may be relative to the manifest. A typical row looks like this:

```json
{"text":"修正済みの日本語書き起こしです。","latent_path":"latents/000001.pt","num_frames":132,"speaker_id":"target_speaker"}
```

Use Japanese text for this Japanese speech model, and use a stable `speaker_id` for recordings of the same voice. The separate data-preparation task can supply the final path and file names when ready; see [数据交接要求](DATASET_HANDOFF_CN.md). This workspace's untouched voice collection remains a source only; it was not organized, transcribed, cropped, encoded, or sent anywhere.

## Start a speaker LoRA

The hardware-adapted starter recipe is [`configs/train_v5_character_8gb.yaml`](configs/train_v5_character_8gb.yaml): BF16, batch 1, gradient accumulation 8, gradient checkpointing, and a 12-second speaker-reference limit. Its 1,200-step schedule is a conservative starter; review it against the final number and quality of approved examples before a long run. The exact target manifest still needs to come from the separate data task.

After that manifest is available, replace `PATH_TO_YOUR_MANIFEST.jsonl` with the actual workspace-relative path:

```powershell
Push-Location .\Irodori-TTS
uv run --no-sync python train.py `
  --config ..\configs\train_v5_character_8gb.yaml `
  --manifest ..\PATH_TO_YOUR_MANIFEST.jsonl `
  --init-checkpoint ..\models\Irodori-TTS-v5-Small\model.safetensors `
  --output-dir ..\outputs\character_v5_lora
Pop-Location
```

The adapter and resume state will be written in `outputs/character_v5_lora/checkpoint_final`. This is the regular v5 LoRA adapter format and must be loaded with the same v5 Small base used for training.

## Useful local links

- [v5 training guide](Irodori-TTS/docs/training.md)
- [v5 README](Irodori-TTS/README.md)
- [v5 checkpoint directory](models/Irodori-TTS-v5-Small/)
- [DACVAE checkpoint directory](models/DACVAE/)

