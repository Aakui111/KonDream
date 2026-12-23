from pathlib import Path
import ctypes, json, os, re, sys, unicodedata
ROOT=Path.cwd(); sys.path.insert(0,str(ROOT))
DLLS=ROOT/'Irodori-TTS/.venv/Lib/site-packages/torch/lib'
os.add_dll_directory(str(DLLS)); os.environ['PATH']=str(DLLS)+os.pathsep+os.environ.get('PATH','')
ctypes.WinDLL(str(DLLS/'cublas64_12.dll'))
import numpy as np, soundfile as sf
from faster_whisper import WhisperModel
OUT=ROOT/'outputs/voice_bench/step_sweep_3000_lora'
STEPS=(8,12,16,20,24,30,40)
LINES={
'short':'おはよう！',
'greeting':'あさくらつき、また会えたね！',
'long':'今日はいい天気だから、駅の近くのパン屋さんまで、一緒に散歩に行こうよ。',
'gentle':'[gentle, reassuring]今日も一日、お疲れさま。',
'question':'[playful, teasing]もしかして、また寝坊したの？',
'rest':'少し休んでから、続きをやろうね。'}
def normalize(text):
 text=re.sub(r'\[[^\]]*\]','',text); text=unicodedata.normalize('NFKC',text); text=''.join(c for c in text if c.isalnum() or c=='ー'); text=''.join(chr(ord(c)-96) if 'ァ'<=c<='ヶ' else c for c in text)
 for word,reading in (("浅倉","あさくら"),("朝倉","あさくら"),("浅蔵","あさくら"),("あさくら月","あさくらつき"),("会えた","あえた"),("逢えた","あえた"),("一日","いちにち"),("1日","いちにち"),("お疲れ様","お疲れさま"),("おつかれさま","お疲れさま"),("良い","いい"),("一緒","いっしょ"),("行こう","いこう"),("お早う","おはよう")): text=text.replace(word,reading)
 return text
def distance(a,b):
 prev=list(range(len(b)+1))
 for i,x in enumerate(a,1):
  row=[i]
  for j,y in enumerate(b,1): row.append(min(row[-1]+1,prev[j]+1,prev[j-1]+(x!=y)))
  prev=row
 return prev[-1]
model=WhisperModel(str(ROOT/'Whisper语音识别模型/whisper-medium'),device='cuda',compute_type='float16',cpu_threads=4,local_files_only=True)
taps=np.sinc(np.arange(-48,49)*.31)*np.hanning(97); taps=(taps/taps.sum()).astype('float32')
rows=list(map(json.loads,(OUT/'timings.jsonl').read_text(encoding='utf8').splitlines())); results=[]
for i,row in enumerate(rows,1):
 audio,sr=sf.read(OUT/row['file'],dtype='float32')
 if sr!=48000 or audio.ndim!=1: raise RuntimeError(f'Unexpected audio format: {row["file"]}')
 samples=np.convolve(audio,taps,mode='same')[::3].copy()
 segments,_=model.transcribe(samples,language='ja',beam_size=5,temperature=0,condition_on_previous_text=False,vad_filter=False)
 heard=''.join(s.text for s in segments); ref=normalize(LINES[row['name']]); edits=distance(ref,normalize(heard))
 result={'steps':row['steps'],'name':row['name'],'seed':row['seed'],'heard':heard,'edits':edits}; results.append(result)
 if i%14==0 or edits: print(f'{i}/{len(rows)} step={row["steps"]} {row["name"]} seed={row["seed"]} edits={edits}',flush=True)
(OUT/'whisper-medium-cuda.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in results),encoding='utf8')
summary=json.loads((OUT/'summary.json').read_text(encoding='utf8'))
for step in STEPS:
 group=[r for r in results if r['steps']==step]
 summary[str(step)]['whisper_exact']=sum(r['edits']==0 for r in group)
 summary[str(step)]['whisper_edits']=sum(r['edits'] for r in group)
 summary[str(step)]['whisper_samples']=len(group)
summary['comparison']={'speedup_vs_24_percent':{str(step):round((1-summary[str(step)]['median_ms']/summary['24']['median_ms'])*100,2) for step in STEPS}}
(OUT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8')
for step in STEPS:
 group=[r for r in results if r['steps']==step]
 print('SUMMARY',step, 'median_ms',summary[str(step)]['median_ms'],'whisper',summary[str(step)]['whisper_exact'],'/',len(group),'edits',summary[str(step)]['whisper_edits'],flush=True)
