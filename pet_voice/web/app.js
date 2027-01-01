'use strict';
const el = id => document.getElementById(id);
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const idle = '等待输入';
let audio, current, clips = [], booted = false;
let finished = false;
let frame = 0;

async function request(path, method = 'GET', data, signal) {
  const response = await fetch(path, {
    method, signal, body: data ? JSON.stringify(data) : undefined,
    headers: data ? {'Content-Type':'application/json'} : {}
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const reason = Array.isArray(error.detail) ? error.detail[0].msg : error.detail;
    throw new Error(reason || '请求失败 ' + response.status);
  }
  return response;
}

const voiceOptions=configureVoiceSteps(el('steps'));
function activeCharId() {
  return window.KonDreamTheme?.getId?.() || 'fubuki';
}
async function wake(){
  booted=false;
  el('error').textContent='';
  el('start').disabled=true;
  try{
    const url='/v1/wake?engine='+encodeURIComponent(voiceOptions.engine.value)+'&character='+encodeURIComponent(activeCharId());
    await request(url,'POST',{});
  }
  catch(e){el('error').textContent=e.message}
}
voiceOptions.engine.addEventListener('change',wake);
async function status() {
  try {
    const info = await (await request('/health')).json();
    booted = info.status === 'ready';
    voiceOptions.setEngines(info.engines);
    el('status').className = info.status;
    el('phase').textContent = {ready:'引擎就绪', idle:'模型已释放',releasing:'释放模型中',loading:'加载模型中', warming:'正在预热', error:'加载失败'}[info.status];
    el('wake').hidden = info.status !== 'idle';
    if(info.status==='idle')el('device').textContent='点击加载模型即可再次合成';
    if (info.error) el('error').textContent = info.error;
    if (booted) {
      voiceOptions.engine.value=info.engine;
      const m = info.runtime;
      const charName = window.KonDreamTheme?.get?.(info.character)?.name || info.character || '';
      const engineLabel = m.engine ? (m.engine + ' · ' + (m.backend || 'local').toUpperCase() + (m.precision ? ' · ' + m.precision.toUpperCase() : '')) : (m.gpu || ('CPU · '+m.threads+' 线程'));
      el('device').textContent = [charName, engineLabel, m.cpu_mode ? 'INT8' : m.graph_slots ? 'CUDA Graph' : '常规模式',
        m.watermarked ? '含水印' : '无水印'].filter(Boolean).join('  ·  ');
    }
  } catch {
    booted = false;
    el('status').className = 'error';
    el('phase').textContent = '服务未连接';
    el('device').textContent = '请运行项目目录中的启动脚本';
  }
  el('start').disabled = !booted;
  for (const b of document.querySelectorAll('.example button')) b.disabled = !booted;
  setTimeout(status, booted ? 5000 : 1200);
}

function draw(clip, offset = 0) {
  const canvas = el('wave'), ctx = canvas.getContext('2d');
  const w = canvas.clientWidth, h = canvas.clientHeight, scale = devicePixelRatio;
  if (canvas.width !== Math.round(w * scale) || canvas.height !== Math.round(h * scale)) {
    canvas.width = Math.round(w * scale);
    canvas.height = Math.round(h * scale);
  }
  ctx.setTransform(scale,0,0,scale,0,0);
  ctx.clearRect(0,0,w,h);
  const bars = Math.max(1,Math.floor(w/5));
  const played = clip ? offset / clip.seconds : 0;
  const buf = clip?.buffer;
  if (buf && clip.bars?.length !== bars) {
    const values = buf.getChannelData(0);
    clip.bars = Array.from({length:bars}, (_,i) => {
      const end = Math.floor((i+1)*values.length/bars);
      let peak = 0;
      for (let j=Math.floor(i*values.length/bars); j<end; j+=4) peak = Math.max(peak,Math.abs(values[j]));
      return Math.sqrt(peak);
    });
  }
  ctx.lineWidth = 2.8;
  ctx.lineCap = 'round';
  const themeStyle = getComputedStyle(document.documentElement);
  const waveActive = themeStyle.getPropertyValue('--wave-active').trim() || '#85f6ff';
  const waveIdle = themeStyle.getPropertyValue('--wave-idle').trim() || '#a7c9eb';
  for (let i=0; i<bars; i++) {
    const height = clip ? Math.max(1,clip.bars[i]*(h-6)) : 1;
    const x = (i+.5)*w/bars;
    ctx.strokeStyle = i/bars < played ? waveActive : waveIdle;
    ctx.beginPath(); ctx.moveTo(x,(h-height)/2); ctx.lineTo(x,(h+height)/2); ctx.stroke();
  }
  const level = clip && offset < clip.seconds ? clip.mouth[Math.floor(offset * clip.mouth_hz)] || 0 : 0;
  el('mouth').value = level;
  el('amount').textContent = level.toFixed(2);
}
window.addEventListener('kondream-character-change', () => {
  draw(current || null, 0);
  if (!current) wake();
});

function refresh() {
  const turn = current;
  if (!turn) return;
  const now = audio.currentTime;
  const active = turn.queue.find(item => item.start <= now && now < item.end);
  if (active) {
    const c = active.clip;
    draw(c, now-active.start);
    el('subtitle').textContent = c.text;
    el('state').textContent = '正在播放  /  ' + String(c.index + 1).padStart(2,'0');
    for (const clip of clips) clip.row.classList.toggle('active', clip === c);
  } else {
    draw();
    el('state').textContent = '正在合成…';
    if (turn.done && now >= turn.next) {
      reset('播放完毕');
      return;
    }
  }
  frame = requestAnimationFrame(refresh);
}

function reset(message) {
  const played = current?.queue.at(-1)?.clip;
  cancelAnimationFrame(frame);
  current = null;
  el('stop').disabled = true;
  el('start').innerHTML = '<span>▶</span> 生成并播放';
  el('state').textContent = message;
  el('save').disabled = !finished;
  clips.forEach(c => c.row.classList.remove('active'));
  const last = message === '播放完毕' ? played : null;
  draw(last, last?.seconds || 0);
}

function stop(message = '已打断') {
  const old = current;
  if (!old) return;
  reset(message);
  old.controller.abort();
  for (const {source} of old.queue) source.stop();
  if (old.id) request('/v1/turns/' + old.id,'DELETE').catch(() => {});
}

function begin() {
  stop();
  el('error').textContent = '';
  audio ??= new AudioContext();
  current = {queue:[], next:0, done:false, controller:new AbortController(), start:performance.now()};
  el('stop').disabled = false;
  el('start').innerHTML = '<span>▶</span> 换句重播';
  el('state').textContent = '正在合成…';
  frame = requestAnimationFrame(refresh);
  return current;
}

function schedule(turn, clip) {
  const source = audio.createBufferSource();
  source.buffer = clip.buffer;
  source.connect(audio.destination);
  const start = Math.max(audio.currentTime + .025, turn.next);
  const end = start + source.buffer.duration;
  source.start(start);
  turn.next = end;
  turn.queue.push({source,clip,start,end});
}

function fail(turn,e) {
  if (current !== turn) return;
  stop('未完成');
  el('error').textContent = e.message;
}

async function play(clip) {
  const turn = begin();
  try {
    await audio.resume();
    if (turn !== current) return;
    schedule(turn,clip);
    turn.done = true;
  } catch(e) { fail(turn,e); }
}

function appendClip(c) {
  clips.push(c);
  const li = c.row = document.createElement('li');
  const button = document.createElement('button');
  button.textContent = '▶';
  button.setAttribute('aria-label','重播第 ' + (c.index+1) + ' 句');
  button.onclick = () => play(c);
  const label = document.createElement('div');
  const caption = document.createElement('span');
  caption.lang = 'ja';
  caption.textContent = c.text;
  caption.ariaDescription = c.text;
  const detail = document.createElement('small');
  detail.textContent = [c.seconds.toFixed(2)+' s',c.cached ? '缓存' : Math.round(c.synthesis_ms)+' ms','种子 '+c.seed].join('  ·  ');
  label.append(caption,detail);
  const link = document.createElement('a');
  link.download = 'voice-' + (c.index+1) + '-seed-' + c.seed + '.wav';
  link.href = c.url = URL.createObjectURL(new Blob([c.bytes], {type:'audio/wav'}));
  link.textContent = '下载';
  li.append(button,label,link);
  el('results').append(li);
  el('empty').hidden = true;
  el('count').textContent = clips.length;
  el('elapsed').textContent = Math.round(clips.reduce((s,c) => s + c.synthesis_ms,0)) + ' ms';
  el('duration').textContent = (clips.reduce((bytes,c) => bytes + c.bytes.length - 44,0) / (2 * clips[0].sample_rate)).toFixed(2) + ' s';
}

async function ingest(turn, text) {
  const chars = Array.from(text);
  for (let i=0;i<chars.length;i+=2) {
    if (current !== turn) return;
    await request('/v1/turns/'+turn.id+'/text','POST',{
      text:chars.slice(i,i+2).join(''), final:i+2>=chars.length
    },turn.controller.signal);
    if (i+2 < chars.length) await pause(80);
  }
}

async function receive(turn,response) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let pending = '';
  try {
    while (current === turn) {
      const {value,done} = await reader.read();
      if (done) throw new Error('语音连接提前结束。');
      pending += value;
      const lines = pending.split('\n');
      pending = lines.pop();
      for (const line of lines) {
        if (current !== turn) return;
        const c = JSON.parse(line);
        if (c.type === 'done') {
          turn.done = finished = true;
          el('save').disabled = false;
          return;
        }
        if (c.type === 'interrupted') return stop();
        if (c.type !== 'audio') throw new Error(c.message || '合成失败。');
        c.bytes = Uint8Array.from(atob(c.wav_base64), x => x.charCodeAt(0));
        delete c.wav_base64;
        c.buffer = await audio.decodeAudioData(c.bytes.buffer.slice(0));
        if (current !== turn) return;
        if (!clips.length) el('first').textContent = Math.round(performance.now()-turn.start) + ' ms';
        schedule(turn,c);
        appendClip(c);
      }
    }
  } finally {
    reader.releaseLock();
  }
}

async function run(quick) {
  if (!booted) return;
  if (!quick && !el('seed').reportValidity()) return;
  const text = quick || el('line').value.trim();
  if (!text) return el('line').focus();
  if (!quick) window.uiSfx?.play('tap_big');
  const simulate = !quick && el('simulate').checked;
  const data = {
    text: simulate ? '' : text, final: !simulate,
    emotion:quick ? 'neutral' : document.querySelector('[name=emotion]:checked').value,
    seed:quick || el('seed').value === '' ? null : Number(el('seed').value),
    engine:voiceOptions.engine.value, steps:Number(el('steps').value)
  };
  const turn = begin();
  finished = false;
  el('save').disabled = true;
  clips.forEach(c => URL.revokeObjectURL(c.url));
  clips = [];
  el('results').replaceChildren();
  el('empty').hidden = false;
  el('subtitle').textContent = '…';
  el('count').textContent = '0';
  for (const id of ['first','duration','elapsed']) el(id).textContent = '—';
  try {
    await audio.resume();
    if (current !== turn) return;
    const created = await (await request('/v1/turns','POST',data)).json();
    turn.id = created.id;
    if (current !== turn) return await request('/v1/turns/'+turn.id,'DELETE');
    const stream = request(created.stream, 'GET', undefined, turn.controller.signal);
    await Promise.all([stream.then(response => receive(turn,response)), simulate ? ingest(turn,text) : null]);
  } catch(e) { fail(turn,e); }
}

// All packets come from encode_wave, which emits the same 44-byte PCM header.
el('save').onclick = () => {
  if (!finished || !clips.length) return;
  const header = clips[0].bytes.slice(0,44);
  const parts = clips.map(c => c.bytes.subarray(44));
  const length = parts.reduce((n,p) => n + p.byteLength,0);
  const view = new DataView(header.buffer);
  view.setUint32(4,length+36,true); view.setUint32(40,length,true);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([header,...parts],{type:'audio/wav'}));
  a.download = 'voice-' + Date.now() + '.wav';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href),10000);
};

el('line').oninput = () => el('length').textContent = el('line').value.length + ' / 1200';
el('line').oninput();
el('start').onclick = () => run();
el('stop').onclick = () => {if(current) window.uiSfx?.play('back');stop()};
for (const b of document.querySelectorAll('.example button')) b.onclick = () => run(b.textContent);
window.addEventListener('keydown', e => {
  if (e.isComposing || e.repeat) return;
  if (e.key==='Escape' && current) el('stop').click();
  if (e.ctrlKey && e.key==='Enter') { e.preventDefault(); run(); }
});
window.addEventListener('pagehide', () => stop());
window.addEventListener('resize', () => { if (!current) draw(); });
reset(idle);
el('wake').onclick = wake;
wake().finally(status);
