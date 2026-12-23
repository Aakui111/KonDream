"""Paired validation and Rust/CUDA listening test for the deployed voice."""
from pathlib import Path
import os,sys,json,hashlib,time,statistics,wave,io
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'outputs/voice_bench/rust_3000_3500_4000'
OUT.mkdir(parents=True,exist_ok=True)
RUN=ROOT/'outputs/fubuki_rust_lora_4000'
ADAPTERS={3000:ROOT/'outputs/fubuki_rust_lora_3000/checkpoint_final',3500:RUN/'checkpoint_0003500',4000:RUN/'checkpoint_0004000'}
def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def dump(name,obj):
    (OUT/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf8')
def validate():
    import evaluate_round2 as ev
    ev.OUT=OUT
    ev.ADAPTERS=ADAPTERS
    ev.SEEDS=[1729,2411,3701,4801,5303]
    ev.torch.set_num_threads(4)
    dist=ev.setup_distributed('cuda')
    args=ev.parse_args(['--config',str(ROOT/'configs/train_v5_fubuki_rust_3000.yaml'),'--manifest',str(ev.DATA/'manifest.jsonl'),'--max-steps','4000','--output-dir',str(OUT),'--no-wandb','--no-progress'])
    cfg=ev.load_run_config(args,is_main_process=True).train_cfg
    ev.configure_tf32(cfg,dist.device,is_main_process=True)
    ckpt=ev.load_checkpoint(ev.BASE)
    mcfg=ev.read_v5_model_config(ckpt.model_config)
    tok=ev.load_tokenizer(ev.BASE,mcfg)
    with ev.init_empty_weights(include_buffers=False):
        model=ev.TextToLatentRFDiT(mcfg,pretrained_backbone_config=ckpt.text_encoder_config,load_pretrained_backbone_weights=False)
    model.load_state_dict(ckpt.state,strict=True,assign=True)
    model.to(dist.device).eval()
    del ckpt
    ev.evaluate(model,tok,cfg,dist)

def generate():
    from pet_voice import engine
    default=(engine.RUNTIME/'config.yaml').read_text(encoding='utf8')
    lines=json.loads((ROOT/'outputs/voice_bench/rust_lora_3000_ab/new/varied/config.json').read_text(encoding='utf8'))['lines']
    lines.update(question='[playful, teasing]もしかして、また寝坊したの？',rest='少し休んでから、続きをやろうね。')
    seeds=[3000,3001,3002]
    cfg=dict(lines=lines,seeds=seeds,steps=24,backend='cuda',dtype='bf16',decoder_math='fp32',reference=str(engine.REFERENCE.relative_to(ROOT)),ref_sha=sha(engine.REFERENCE),engine_sha=sha(engine.BINARY),models={})
    rows=[]
    for n,adapter in ADAPTERS.items():
        sub=OUT/str(n)
        sub.mkdir(exist_ok=True)
        engine.RUNTIME=sub
        path=ROOT/f'outputs/fubuki_rust_lora_{n}_merged/Irodori-TTS-v5-Small'
        config=default.replace('fubuki_rust_lora_3000_merged',f'fubuki_rust_lora_{n}_merged')
        assert path.relative_to(ROOT).as_posix() in config
        (sub/'config.yaml').write_text(config,encoding='utf8')
        cfg['models'][n]=dict(adapter=sha(adapter/'adapter_model.safetensors'),model=sha(path/'model.safetensors'))
        if n==3000:assert cfg['models'][n]['model']=='a631014e83a12a87332b03e1f2d56d9502eabf22f549a3afa1f27eb8e2a9d4b3'
        voice=engine.Voice()
        try:
            voice.warmup()
            for i,seed in enumerate(seeds,1):
                for k,t in lines.items():
                    c=voice.synthesize(t,steps=24,seed=seed)[0]
                    assert c.seed==seed and c.seconds>0 and c.sample_rate==48000
                    dst=sub/f'{k}_{seed}.wav'
                    dst.write_bytes(c.wav)
                    rows.append(dict(step=n,line=k,rep=i,seed=seed,count=1,files=[dst.relative_to(OUT).as_posix()],seconds=c.seconds,peak=c.peak,ms=c.ms,sha=sha(dst)))
                    print(n,k,seed,c.seconds,c.ms,flush=True)
        finally:voice.close()
        dump('config.json',cfg)
    assert len(set(m['adapter'] for m in cfg['models'].values()))==3
    assert len(set(m['model'] for m in cfg['models'].values()))==3
    with (OUT/'timings.jsonl').open('w',encoding='utf8') as f:
        for r in rows:print(json.dumps(r),file=f)
    for key in lines:
        with wave.open(str(OUT/f'{key}_ABC.wav'),'wb') as w:
            w.setparams((1,2,48000,0,'NONE',''))
            for i,n in enumerate(ADAPTERS):
                if i:w.writeframes(bytes(48000))
                with wave.open(str(OUT/str(n)/f'{key}_3000.wav'),'rb') as src:
                    w.writeframes(src.readframes(src.getnframes()))
if __name__=='__main__':
    {'validate':validate,'generate':generate}[sys.argv[1]]()

