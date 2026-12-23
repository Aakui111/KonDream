"""Paired checks on the original holdout. Run via uv run --no-sync from Irodori-TTS."""
import argparse
import csv
import hashlib
import json
import math
import os
import sys
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'datasets/fubuki_round1'
OUT = ROOT / 'outputs/fubuki_round2'
BASE = ROOT / 'models/Irodori-TTS-v5-Small/model.safetensors'
ADAPTERS = {
    50: ROOT / 'outputs/fubuki_round1/checkpoint_final',
    70: OUT / 'checkpoint_0000070',
    100: OUT / 'checkpoint_final',
}
SEEDS = [1729, 2411, 4001, 7103, 9901]
os.environ.update(HF_HUB_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1', WANDB_MODE='disabled')
sys.path.insert(0, str(ROOT / 'Irodori-TTS'))

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
import torch
from accelerate import init_empty_weights
from scipy.signal import resample_poly
from irodori_tts.checkpoint import load_checkpoint, load_tokenizer, read_v5_model_config
from irodori_tts.inference_runtime import InferenceRuntime, RuntimeKey, SamplingRequest
from irodori_tts.lora import load_lora_adapter
from irodori_tts.model import TextToLatentRFDiT
from irodori_tts.training.cli import load_run_config, parse_args
from irodori_tts.training.config_checks import configure_tf32
from irodori_tts.training.data import build_training_data
from irodori_tts.training.distributed import setup_distributed
from irodori_tts.training.step import StepContext
from irodori_tts.training.validation import run_validation


def evaluate(model, tokenizer, cfg, dist):
    # Cache all ten collated examples, including the reference choices, once.
    data = build_training_data(model.cfg, cfg, tokenizer, dist)
    batches = list(data.valid_loader)
    if len(batches) != 10 or cfg.batch_size != 1:
        raise ValueError('Unexpected holdout split')
    ctx = StepContext(cfg, dist.device, cfg.precision == 'bf16', model.cfg.use_duration_predictor)
    results = {}
    for step, path in ADAPTERS.items():
        name = f'step_{step}'
        model = load_lora_adapter(model, path, is_trainable=False, adapter_name=name, torch_device='cuda')
        model.eval()
        if model.active_adapter != name:
            raise RuntimeError(f'Cannot activate {name}')
        losses = []
        for seed in SEEDS:
            torch.manual_seed(seed)
            metrics = run_validation(model, batches, ctx, distributed=False)
            if metrics['num_samples'] != 10 or not math.isfinite(metrics['loss']):
                raise RuntimeError(metrics)
            losses.append(metrics['loss'])
            print(f'validation step={step} seed={seed} loss={losses[-1]:.7f}', flush=True)
        results[step] = {'losses': losses, 'mean': mean(losses)}
    report = {'seeds': SEEDS, 'held_out_samples': 10, 'checkpoints': results}
    (OUT / 'paired_validation.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('Means:', {step: row['mean'] for step, row in results.items()}, flush=True)


def audition():
    samples = OUT / 'samples'
    samples.mkdir(exist_ok=True)
    key = RuntimeKey(checkpoint=str(BASE), model_device='cuda', model_precision='bf16',
                     codec_repo=str(ROOT / 'models/DACVAE/weights.pth'), codec_device='cpu')
    # The project's runtime casts floating-point buffers while preserving complex ones.
    runtime = InferenceRuntime.from_key(key)
    torch.cuda.empty_cache()
    with (DATA / 'selection.csv').open(encoding='utf-8-sig', newline='') as f:
        rows = {r['id']: r for r in csv.DictReader(f)}
    refs = ['014', '007', '004']
    if any(rows[k]['split'] != 'train' for k in refs):
        raise ValueError('References must be training examples')
    sr = 48000
    meter = pyln.Meter(sr)
    log = {'synthetic': True, 'sample_rate': sr, 'order': [50, 100], 'gap_seconds': 0.6,
           'seed': 1729, 'sampling_steps': 40, 'cases': {}}
    for key_id, ref_ids in [('310', []), ('009', refs)]:
        if rows[key_id]['split'] != 'valid':
            raise ValueError(key_id)
        text = rows[key_id]['text']
        ref_paths = [str(DATA / 'latents' / f'{i}.pt') for i in ref_ids] or None
        case = {'text': text, 'reference_ids': ref_ids, 'files': {}}
        audio = {}
        for step, folder in ADAPTERS.items():
            req = SamplingRequest(text=text, seed=log['seed'], num_steps=log['sampling_steps'],
                                  max_seconds=8.0, ref_latents=ref_paths, lora_adapter=str(folder))
            result = runtime.synthesize(req, log_fn=None)
            x = result.audio.detach().float().cpu().numpy().reshape(-1)
            if (result.sample_rate != sr or result.used_seed != log['seed'] or
                    not np.isfinite(x).all() or np.max(np.abs(x)) < 0.01 or len(x) < sr):
                raise RuntimeError(f'Invalid audio at step {step}')
            loudness = meter.integrated_loudness(x)
            peak = np.max(np.abs(resample_poly(x, 4, 1)))
            gain = min(-18.0 - float(loudness), -1.5 - 20 * math.log10(peak))
            audio[step] = x * (10 ** (gain / 20))
            wav = samples / f'holdout_{key_id}_step{step}.wav'
            sf.write(wav, audio[step], sr, subtype='PCM_16')
            case['files'][step] = {'file': wav.name, 'seconds': len(x)/sr, 'gain_db': gain,
                                   'lufs': float(meter.integrated_loudness(audio[step])),
                                   'adapter': str(runtime.model.active_adapter),
                                   'sha256': hashlib.sha256(wav.read_bytes()).hexdigest(),
                                   'messages': result.messages}
            print(wav.name, len(x)/sr, 'seconds', flush=True)
        if len({item['adapter'] for item in case['files'].values()}) != len(ADAPTERS):
            raise RuntimeError('Duplicate active adapters')
        clip = np.concatenate([audio[50], np.zeros(round(sr * log['gap_seconds'])), audio[100]])
        sf.write(samples / f'holdout_{key_id}_round1_vs_round2.wav', clip, sr, subtype='PCM_16')
        log['cases'][key_id] = case
        (samples / 'audition.json').write_text(json.dumps(log, indent=2, ensure_ascii=False), encoding='utf-8')
    runtime.unload()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['validate', 'audition'])
    mode = parser.parse_args().mode
    torch.set_num_threads(4)
    dist = setup_distributed('cuda')
    if torch.cuda.mem_get_info()[0] < 6100 * 1024**2:
        raise RuntimeError('GPU busy, defer validation')
    if mode == 'audition':
        audition()
        return
    args = parse_args(['--config', str(DATA / 'train.yaml'), '--manifest', str(DATA / 'manifest.jsonl'),
                       '--max-steps', '100', '--output-dir', str(OUT), '--no-wandb', '--no-progress'])
    cfg = load_run_config(args, is_main_process=True).train_cfg
    configure_tf32(cfg, dist.device, is_main_process=True)
    ckpt = load_checkpoint(BASE)
    mcfg = read_v5_model_config(ckpt.model_config)
    tokenizer = load_tokenizer(BASE, mcfg)
    # Materialize the frozen base only once on this 8 GiB device.
    with init_empty_weights(include_buffers=False):
        model = TextToLatentRFDiT(mcfg, pretrained_backbone_config=ckpt.text_encoder_config,
                                   load_pretrained_backbone_weights=False)
    model.load_state_dict(ckpt.state, strict=True, assign=True)
    model.to(dist.device).eval()
    del ckpt
    evaluate(model, tokenizer, cfg, dist)


if __name__ == '__main__':
    main()
