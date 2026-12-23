"""Offline v5 load check. Does not open any dataset, run a forward pass or save a checkpoint."""
from pathlib import Path
from dataclasses import replace
import os
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT / 'Irodori-TTS'
sys.path.insert(0, str(REPO))
os.environ.update(HF_HUB_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1', WANDB_MODE='disabled')

import torch
from irodori_tts.training.checkpoint_init import load_run_base
from irodori_tts.training.cli import load_run_config, parse_args
from irodori_tts.training.config_checks import resolve_mode_settings, resolve_precision, validate_run_config
from irodori_tts.training.distributed import setup_distributed
from irodori_tts.training.model_setup import build_training_model, build_optimization
from irodori_tts.training.text_assets import load_text_tokenizer


def main():
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError('CUDA with BF16 is required by this preset.')
    print(torch.cuda.get_device_name(0), torch.__version__, 'CUDA', torch.version.cuda, flush=True)
    # The upstream parser requires a nonempty manifest option even for config validation.
    # This marker is never accessed. No loader is created.
    options = parse_args(['--config', str(ROOT/'configs/train_v5_character_8gb.yaml'),
                          '--manifest', 'UNUSED_PREFLIGHT_ONLY', '--no-wandb', '--device', 'cuda',
                          '--init-checkpoint', str(ROOT/'models/Irodori-TTS-v5-Small/model.safetensors')])
    dist = setup_distributed(options.device)
    run = resolve_mode_settings(load_run_config(options, is_main_process=True))
    for warning in validate_run_config(run):
        print(warning)
    run = replace(run, train_cfg=resolve_precision(run.train_cfg,dist.device,is_main_process=True))
    base = load_run_base(run)
    tokenizer = load_text_tokenizer(run,base,dist)
    model = build_training_model(run,tokenizer,dist,base).raw_model
    del base
    optimizer, scheduler = build_optimization(model,run.train_cfg,dist)
    assert not optimizer.state and scheduler is not None
    trainable = [(name,p) for name,p in model.named_parameters() if p.requires_grad]
    assert any('lora_A' in name for name,_ in trainable)
    assert all(p.is_cuda and p.grad is None for _,p in trainable)
    print('CUDA allocated at load, peak MiB:', round(torch.cuda.max_memory_allocated()/2**20,1))
    print('PASS: v5 base, tokenizer, LoRA, AdamW and schedule loaded offline. No dataset, no training, no optimizer steps.')


if __name__ == '__main__':
    main()
