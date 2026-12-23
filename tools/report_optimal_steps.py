"""Build local results and blind listening page for the step sweep."""
import json
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'outputs/voice_bench/step_sweep_3000_lora'
VAL = OUT / 'validation'


def main():
    initial = json.loads((OUT / 'summary.json').read_text(encoding='utf-8'))
    summary = json.loads((VAL / 'summary.json').read_text(encoding='utf-8'))
    config = json.loads((VAL / 'config.json').read_text(encoding='utf-8'))
    rows = [json.loads(x) for x in (VAL / 'timings.jsonl').read_text(encoding='utf-8').splitlines()]
    asr = [json.loads(x) for x in (VAL / 'whisper-medium-cuda.jsonl').read_text(encoding='utf-8').splitlines()]
    assert len(rows) == len(asr) == 300
    baseline = summary['24']
    eligible = [int(s) for s, v in summary.items() if v['exact'] >= baseline['exact'] and v['edits'] <= baseline['edits']]
    recommended = min(eligible, key=lambda s: summary[str(s)]['median_ms'])
    for s, v in summary.items():
        v['saved_vs_24_pct'] = round((1 - v['median_ms'] / baseline['median_ms']) * 100, 2)
        pairs = []
        for r in rows:
            if r['steps'] == int(s):
                b = next(x for x in rows if x['steps'] == 24 and (x['name'], x['seed']) == (r['name'], r['seed']))
                pairs.append(1 - r['ms'] / b['ms'])
        v['median_paired_time_saving_pct'] = round(statistics.median(pairs) * 100, 2)
    results = dict(recommended_by_asr_rule=recommended, rule=config['selection_rule'], summary=summary)
    (OUT / 'recommendation.json').write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding='utf-8')
    table = ['|采样步数|中位耗时|相对24步节省|转写完全一致|归一化编辑数|', '|---:|---:|---:|---:|---:|']
    for s, v in summary.items():
        table.append(f"|{s}|{v['median_ms']:.2f} ms|{v['saved_vs_24_pct']:.1f}%|{v['exact']}/{v['count']}|{v['edits']}|")
    first_table = ['|采样步数|中位耗时|转写完全一致|', '|---:|---:|---:|']
    for s in ('8', '12', '16', '20', '24', '30', '40'):
        v = initial[s]
        first_table.append(f"|{s}|{v['median_ms']:.2f} ms|{v['whisper_exact']}/18|")
    differences = []
    for name in config['lines']:
        counts = ', '.join(f"{s}步 {sum(r['edits'] for r in asr if r['steps']==int(s) and r['name']==name)}" for s in summary)
        differences.append(f'- `{name}`：{counts}')
    same_frames = all(len({r['frames'] for r in rows if r['name'] == n and r['seed'] == seed}) == 1
                      for n in config['lines'] for seed in config['seeds'])
    supplemental = json.loads((OUT / 'paired_20_24/summary.json').read_text(encoding='utf-8'))
    saving20 = (1 - supplemental['20']['median_ms'] / supplemental['24']['median_ms']) * 100
    paired_supplement = f'''## 20步补测（独立配对批次）

同一批12句、5种子，各60条，共120条，20与24步交错配对。批次间可能存在GPU频率或负载变化，不能用其绝对耗时与上一表直接比较。

|步数|中位耗时|转写完全一致|归一化编辑数|
|---:|---:|---:|---:|
|20|{supplemental['20']['median_ms']:.2f} ms|{supplemental['20']['exact']}/60|{supplemental['20']['edits']}|
|24|{supplemental['24']['median_ms']:.2f} ms|{supplemental['24']['exact']}/60|{supplemental['24']['edits']}|

20步在该批次省时约{saving20:.2f}%。两档总编辑数仅差1，不足以证明可感知质量差异；因此也不能据此证明20步有明显质量劣势。
原始数据在 `paired_20_24/`。两次24步基线中位耗时不同，说明绝对延迟受运行条件影响；使用同批配对比较。
'''
    report = f'''# 当前3000步合并LoRA：采样步数比较

按预先记录的“相对24步转写完全一致数不降低、总编辑数不增加，选择中位耗时最低者”规则，候选为 **{recommended}步**。
这只是本机速度与ASR文本一致性的折中候选，并不等于人耳音质最优。默认配置仍为24步。

## 扩展复测（主要依据）

12句新的文本 × 5个新种子 × 5档采样步数，共300条音频。包含较长句、疑问、安慰、调侃、数字、操作指令。
相同文本/种子在各档之间配对，档位顺序固定种子打乱，每档先预热。各档都用Rust/CUDA、BF16、FP32解码和同一参考。

{chr(10).join(table)}

以上耗时为Python适配器观察的完整本机请求耗时，包含HTTP/线程轮询、WAV读取及峰值计算，并非仅RF采样耗时。引擎内计时也保存在原始JSONL中。
不是重复多次后取单个样本的稳定耗时；各句长度不同，绝对毫秒数只适合本次配对比较。

## 第一轮筛选

6句 × 3种子 × 7档，共126条。与扩展批次的文本和种子不同，不将两批次绝对耗时直接混合。

{chr(10).join(first_table)}

{paired_supplement}
## 解释与限制

- 合计546条语音（126条初筛 + 300条扩展复测 + 120条20/24补测）；扩展批次确认各配对音频帧数相同：{same_frames}。
- 主模型和LoRA结构不因采样步数变化。各档在同一进程运行，内存池会复用，因此不能据累计池统计推导每档独立显存节省。
- 原始转写、项目归一化编辑数和预先登记的字形等价规则均保留。编辑数可能来自汉字/假名差异或识别器误判，不能直接当成发音错误数。
- 默认候选为16步，保守档24步。没有进行人工盲听、说话人相似度或情绪保真评分。更少步数即使转写一致，也可能有噪声、音色和韵律差异。
- 这里只有12个新句型、每句5个种子；不足以证明任意新文本或其他LoRA都适用。
- 当前默认24步未改动。可先在试听页盲听候选与24/40步，确认能接受后再设为日常档。

## 转写分数的实际含义

24步的37/60完全一致不能理解成只有37条发音正确。比如“おかえり／お帰り”“とき／時”“みなかった／見なかった”以及句尾长音，在固定评分规则下可能被计为编辑；3000步模型、参考和识别器也有各自局限。
归一化规则在识别前保存，没有为得到某个步数结论而事后修改。16步与24步的汇总统计相同，也不表示它们每条录音都等效。12步总编辑数反而更少、完全一致数少1条，说明16步是按既定规则选出的候选，数据不能证明16步在主观质量上优于12步；这些小差异未做统计显著性检验。

## 扩展批次逐句归一化编辑数

{chr(10).join(differences)}

试听页：[步数对照与盲听.html](步数对照与盲听.html)

模型SHA256：`{config['model_sha256']}`；引擎SHA256：`{config['engine_sha256']}`。
模型配置、参考哈希和候选选择规则见 `validation/config.json`。
'''
    (OUT / '对比报告.md').write_text(report, encoding='utf-8')
    data = dict(summary=summary, recommended=recommended, lines=config['lines'], seeds=config['seeds'], steps=list(map(int, summary)))
    data_json = json.dumps(data, ensure_ascii=False).replace('</', '<\\/')
    page = '''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>采样步数对照</title>
<style>body{font-family:system-ui,sans-serif;background:#f4f6f8;color:#172534;max-width:1050px;margin:30px auto;padding:0 20px}section{background:#fff;border-radius:12px;padding:20px;margin:18px 0}table{border-collapse:collapse;width:100%}td,th{text-align:right;border-bottom:1px solid #ddd;padding:10px}td:first-child,th:first-child{text-align:left}select,button{padding:9px;font:inherit;margin:4px}audio{width:100%}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:18px}.bar{height:22px;background:#3e6fd5;border-radius:4px;margin:5px 0}.muted{color:#526579}h2{margin-top:0}#blindmap{padding:10px;font-weight:bold}.control{padding:10px;background:#eef3fa}</style>
<h1>当前3000步LoRA · 采样步数对照</h1><p id="lead"></p><p class="muted">546条音频：初筛126条，扩展复测300条，20/24步补测120条。下表为扩展复测5档结果，20步补测另见完整报告。转写一致不代表音色与自然度相同；默认24步未修改。</p>
<p><a href="对比报告.md">完整报告（含20步补测）</a> · <a href="recommendation.json">原始汇总</a></p><section><h2>速度与转写</h2><table><thead><tr><th>步数</th><th>中位耗时</th><th>比24步省时</th><th>一致条数</th><th>编辑数</th></tr></thead><tbody id="stats"></tbody></table><div id="chart"></div></section>
<section><h2>配对试听</h2><div class="control"><label>句子 <select id="line"></select></label><label>种子 <select id="seed"></select></label><button id="refresh">更新音频</button></div><p id="target"></p><div id="audios" class="grid"></div></section>
<section><h2>盲听候选与24步</h2><p class="muted">使用上方选中的句子和种子。先听A/B再揭晓，每次点重新随机都会重排。</p><button id="shuffle">重新随机</button><button id="reveal">揭晓</button><div id="blind" class="grid"></div><div id="blindmap"></div></section>
<script>const D=__DATA__;let mapping=[];
document.querySelector('#lead').textContent=`按“转写统计不劣于24步，选中位耗时最低者”的规则，候选为 ${D.recommended} 步。`;
for(const s of D.steps){const v=D.summary[s];document.querySelector('#stats').insertAdjacentHTML('beforeend',`<tr><td>${s}</td><td>${v.median_ms.toFixed(2)} ms</td><td>${v.saved_vs_24_pct.toFixed(1)}%</td><td>${v.exact}/${v.count}</td><td>${v.edits}</td></tr>`);const max=Math.max(...Object.values(D.summary).map(x=>x.median_ms));document.querySelector('#chart').insertAdjacentHTML('beforeend',`<p>${s}步 · ${v.median_ms.toFixed(0)} ms</p><div class="bar" style="width:${100*v.median_ms/max}%"></div>`)}
for(const [key,text] of Object.entries(D.lines)){let o=new Option(key+' · '+text.slice(0,25),key);document.querySelector('#line').add(o)}for(const s of D.seeds)document.querySelector('#seed').add(new Option(s,s));
function player(label,s){const el=document.createElement('div');const title=document.createElement('b');title.textContent=label;const audio=document.createElement('audio');audio.controls=true;audio.preload='none';audio.src=`validation/${s}/${document.querySelector('#line').value}_${document.querySelector('#seed').value}.wav`;audio.addEventListener('play',()=>document.querySelectorAll('audio').forEach(a=>{if(a!==audio)a.pause()}));el.append(title,audio);return el}
function blind(){document.querySelectorAll('audio').forEach(a=>a.pause());let options=D.recommended===24?[16,24]:[D.recommended,24];mapping=Math.random()<.5?options:options.slice().reverse();const el=document.querySelector('#blind');el.replaceChildren(...mapping.map((s,i)=>player(i?'B':'A',s)));document.querySelector('#blindmap').textContent=''}
function render(){document.querySelectorAll('audio').forEach(a=>a.pause());document.querySelector('#target').textContent=D.lines[document.querySelector('#line').value];document.querySelector('#audios').replaceChildren(...D.steps.map(s=>player(s+'步',s)));blind()}
document.querySelector('#refresh').onclick=render;document.querySelector('#shuffle').onclick=blind;document.querySelector('#reveal').onclick=()=>document.querySelector('#blindmap').textContent=`A = ${mapping[0]}步，B = ${mapping[1]}步`;render();</script></html>'''.replace('__DATA__', data_json)
    responsive = '''<style>
*{box-sizing:border-box;letter-spacing:0}
body{overflow-wrap:anywhere}
section{background:transparent;border-radius:0;padding:20px 0;border-top:1px solid #ccd3da}
.control{background:transparent;padding:0;display:flex;align-items:center;flex-wrap:wrap;gap:8px}
.control label{min-width:0;max-width:100%}
select{max-width:100%;min-width:0}#line{width:380px}
.grid{grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr))}.grid>div{min-width:0}
@media(max-width:600px){body{padding:0 14px;margin:20px auto}h1{font-size:24px}td,th{font-size:13px;padding:7px 3px}select{margin:4px 0}#line{width:100%}.control label:first-child{width:100%}}
</style>'''
    page = page.replace('<h1>', responsive + '<h1>', 1)
    (OUT / '步数对照与盲听.html').write_text(page, encoding='utf-8')
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
