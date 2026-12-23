"""Build the separate, provisional v5 round-one dataset from the checked Japanese lines."""
import csv
import hashlib
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'datasets/fubuki_round1'
SRC = ROOT / '白上吹雪_游戏语音'
PLAN = SRC / 'AI训练整理'
REPO = ROOT / 'Irodori-TTS'
sys.path.insert(0, str(REPO))
os.environ.update(HF_HUB_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1', WANDB_MODE='disabled')

import numpy as np
import soundfile as sf
import torch
import yaml
from irodori_tts.codec import DACVAECodec
from irodori_tts.training.data import split_train_valid_indices


def csv_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as fp:
        return list(csv.DictReader(fp))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]


def write_jsonl(path, records):
    path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records),
                    encoding='utf-8', newline='\n')


def select_lines():
    raw = {int(r['序号']): r for r in csv_rows(SRC/'语音清单.csv')}
    checks = {r['id']:r for r in read_jsonl(DATA/'whisper_small.jsonl')}
    whole = {(r['source'],r['model']):r for r in read_jsonl(DATA/'whole_check.jsonl')}
    plan = csv_rows(PLAN/'00_训练分层总表_待听校.csv')
    if len(raw) != 340 or len(plan) != 404 or len(checks) != 262:
        raise ValueError('The review snapshot has changed. Recheck the pilot selection.')
    for r in raw.values():
        if sha(SRC/r['音频路径']) != r['WAV_SHA256']:
            raise ValueError(r['音频路径'])
    result = []
    for line in (DATA/'pilot_ja.txt').read_text(encoding='utf-8-sig').splitlines():
        key, text = line.split(maxsplit=1)
        sid = int(key.split('-')[0])
        source = raw[sid]
        group = [r for r in plan if int(r['原语音序号'])==sid]
        allowed = [r for r in group if r['训练层级建议'] in ('主训练候选', '短句补充')]
        parts = [r for r in allowed if '-' not in key or r['样本ID']==key]
        if not parts or any(r['复核状态']!='待听校' or r['纳入训练']!='否' for r in group):
            raise ValueError(f'{key}: check review decisions before rebuilding this pilot')
        if source['角色名称'] != '白上吹雪' or not text.strip():
            raise ValueError(key)
        part = parts[0]
        if len({r['建议数据集'] for r in parts}) != 1:
            raise ValueError(f'split mismatch {key}')
        if '-' in key:
            wav = (PLAN/part['音频文件']).resolve()
        else:
            wav = (SRC/source['音频路径']).resolve()
        digest = sha(wav)
        if '-' not in key and len(group)>1:
            medium, small = (whole[sid, model] for model in ('medium','small'))
            if not digest == medium['sha256'] == small['sha256']:
                raise ValueError(key)
            asr1, asr2 = medium['asr'], small['asr']
        else:
            record = checks[part['样本ID']]
            if digest != record['sha256'] or max(record['edge_l'], record['edge_r'])>.01:
                raise ValueError(f'{key}: changed or sharp boundary')
            asr1, asr2 = part['日语转写_待核'], record['asr']
        x, sr = sf.read(wav, dtype='float32')
        if sr!=48000 or x.ndim!=1 or not (1.25 <= len(x)/sr <= 10) or not np.isfinite(x).all():
            raise ValueError(f'{key}: length, channels or sampling rate')
        if np.max(np.abs(x))>=.99996 or np.mean(x*x)<1e-5:
            raise ValueError(f'{key}: signal level')
        result.append(dict(id=key, group=part['来源分组'],
                           split={'训练建议':'train','验证建议':'valid'}[part['建议数据集']],
                           text=text, speaker_id=part['训练说话人ID'],seconds=len(x)/sr,
                           file=wav.relative_to(ROOT).as_posix(),sha256=digest,
                           source_sha256=source['WAV_SHA256'],medium=asr1,small=asr2,
                           review='首轮试训用日文校正稿，未完成人工听校'))
    for field in ('group','source_sha256','sha256','text'):
        if len({r[field] for r in result})!=len(result):
            raise ValueError(f'duplicate {field}')
    if len({r['speaker_id'] for r in result})!=1:
        raise ValueError('speaker mismatch')
    return result


def main():
    if (DATA/'manifest.jsonl').exists():
        raise FileExistsError('Round-one manifest already exists. Keep its row order for resume.')
    torch.set_num_threads(4)
    rows = select_lines()
    sets = {s: [r for r in rows if r['split']==s] for s in ('train','valid')}
    counts = {s:len(items) for s, items in sets.items()}
    if counts != {'train':100,'valid':10}:
        raise ValueError(counts)
    seed, ratio = 0, len(sets['valid'])/len(rows)
    # The upstream trainer splits by a seeded permutation. Match the planned holdout
    # by filling the sampled positions with the corresponding source groups.
    indices = split_train_valid_indices(num_samples=len(rows),valid_ratio=ratio,seed=seed)
    ordered = [None] * len(rows)
    for (s,items),idx in zip(sets.items(), indices, strict=True):
        for i,r in zip(idx.tolist(),items,strict=True):
            ordered[i] = r
            r['manifest_line'] = i+1
    seconds = {s:round(sum(r['seconds'] for r in items),3) for s,items in sets.items()}
    print('Source hashes OK: 340. Single-speaker pilot, no shared sources',counts,seconds,flush=True)
    (DATA/'latents').mkdir(exist_ok=True)
    codec = DACVAECodec.load(repo_id=str(ROOT/'models/DACVAE/weights.pth'),device='cuda',
                             deterministic_encode=True, normalize_db=-16.)
    manifest = []
    for i,r in enumerate(ordered):
        x,sr = sf.read(ROOT/r['file'],dtype='float32')
        latent = codec.encode_waveform(torch.from_numpy(x)[None],sr)[0].cpu().float().contiguous()
        if tuple(latent.shape)!=(math.ceil(len(x)/1920),32) or not torch.isfinite(latent).all() or not 25<=len(latent)<=500:
            raise ValueError((r['id'],latent.shape,len(x)/1920))
        name = f"latents/{r['id']}.pt"
        torch.save(latent,DATA/name)
        manifest.append(dict(text=r['text'],latent_path=name,num_frames=len(latent),speaker_id=r['speaker_id']))
        if (i+1)%20==0 or i==0:
            print(f'Encoded {i+1}/{len(rows)}',flush=True)
    for r in manifest:
        z = torch.load(DATA/r['latent_path'],map_location='cpu',weights_only=True)
        if z.shape != (r['num_frames'],32) or not torch.isfinite(z).all():
            raise RuntimeError(r['latent_path'])
    # One pass over the 100 training sources. Freeze duration on this short, expressive corpus.
    config = yaml.safe_load((ROOT/'configs/train_v5_character_8gb.yaml').read_text(encoding='utf8'))
    config['train'].update(seed=seed,valid_ratio=ratio,valid_every=10,log_every=1,save_every=10,
                           checkpoint_best_n=0,progress=False,learning_rate=.0001,warmup_steps=5,
                           stable_steps=35,max_steps=50,gradient_accumulation_steps=2,
                           lora_modules_to_save='none', duration_loss_weight=0.0,length_repeat=None,
                           output_dir='../outputs/fubuki_round1',wandb_mode='disabled')
    config['sampling']['full_probability'] = 1.0
    (DATA/'train.yaml').write_text(yaml.safe_dump(config,sort_keys=False,allow_unicode=True),encoding='utf-8')
    with (DATA/'selection.csv').open('w',encoding='utf-8-sig',newline='') as fp:
        writer=csv.DictWriter(fp,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    write_jsonl(DATA/'manifest.jsonl',manifest)
    info=dict(counts=counts,seconds=seconds,seed=seed,valid_ratio=ratio,source_overlap=0,
              manifest_sha256=sha(DATA/'manifest.jsonl'),config_sha256=sha(DATA/'train.yaml'),
              frames=sum(r['num_frames'] for r in manifest),base='Irodori-TTS-v5-Small',
              codec='DACVAE 48000 Hz, 25 fps, float32, deterministic, -16 dB in memory',
              review='pilot only, no human approval',video_audio_clips=0)
    (DATA/'summary.json').write_text(json.dumps(info,indent=2,ensure_ascii=False),encoding='utf-8')
    print('Readback OK',info,flush=True)


if __name__=='__main__':
    main()
