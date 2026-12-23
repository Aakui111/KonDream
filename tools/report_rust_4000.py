from pathlib import Path
import json,statistics,html,wave,csv
root=Path(__file__).resolve().parents[1]
out=root/'outputs/voice_bench/rust_3000_3500_4000'
def read(name):return json.loads((out/name).read_text(encoding='utf8'))
cfg=read('config.json')
metrics=read('paired_validation.json')
rows=list(map(json.loads,(out/'timings.jsonl').read_text(encoding='utf8').splitlines()))
heard={r['file']:r for r in map(json.loads,next(out.glob('whisper-medium-*.jsonl')).read_text(encoding='utf8').splitlines())}
assert len(rows)==len(heard)==54
lookup={}
for r in rows:
 f=r['files'][0]
 with wave.open(str(out/f)) as audio: assert audio.getnframes()>0 and audio.getframerate()==48000
 lookup[r['line'],r['seed'],r['step']]=f
assert len(lookup)==54
steps=[3000,3500,4000]
page="""<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>三版音色试听</title>
<style>body{font:16px/1.65 "Microsoft YaHei",sans-serif;color:#153e38;background:#f4f6f2;max-width:1120px;margin:30px auto;padding:14px}section,header{background:white;border-radius:18px;padding:20px;margin-bottom:18px}header{background:#163f38;color:white}h1,h2{margin:0 0 10px;font-size:21px}article{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}audio{display:block;width:100%;margin:8px 0;height:38px}small{color:#48655c}select{font:inherit;padding:4px 10px}article[hidden]{display:none}@media(max-width:760px){article{grid-template-columns:1fr}}</style>
<header><h1>日语音色试听　3000 / 3500 / 4000 步</h1>同一 Rust CUDA 引擎、003 参考音频、24 步采样。点击播放会暂停其他录音。<p>随机种子 <select id="seed"><option>3000</option><option>3001</option><option>3002</option></select></p>下方小字为 Whisper medium 转写，仅辅助核对发音。</header>"""
for line in ['greeting','gentle','question','short','long','rest']:
 page+='<section><h2>'+html.escape(cfg['lines'][line])+'</h2>'
 for seed in cfg['seeds']:
  page+=f'<article data-seed="{seed}">'
  for n in steps:
   f=lookup[line,seed,n]
   page+=f'<div><b>{n} 步</b><audio controls preload="none" src="{f}"></audio><small>{html.escape(heard[f]["text"])}</small></div>'
  page+='</article>'
 page+='</section>'
page+="""<script>const s=document.getElementById("seed");s.onchange=()=>{document.querySelectorAll("audio").forEach(a=>a.pause());document.querySelectorAll("article").forEach(a=>a.hidden=a.dataset.seed!==s.value)};s.onchange();document.addEventListener('play',e=>document.querySelectorAll('audio').forEach(a=>{if(a!==e.target)a.pause()}),true)</script>"""
(out/'三版试听.html').write_text(page,encoding='utf8')
with (out/'数据.csv').open('w',newline='',encoding='utf-8-sig') as f:
 w=csv.writer(f);w.writerow(['训练步数','文本','种子','时长秒','耗时毫秒','文件','转写','编辑距离'])
 for r in rows:
  x=r['files'][0];w.writerow([r['step'],cfg['lines'][r['line']],r['seed'],r['seconds'],r['ms'],x,heard[x]['text'],heard[x]['edits']])
for n in steps:
 rs=[r for r in rows if r['step']==n]
 print(n,metrics['checkpoints'][str(n)],statistics.median(r['ms'] for r in rs),[r['files'][0] for r in rs if heard[r['files'][0]]['edits']])
