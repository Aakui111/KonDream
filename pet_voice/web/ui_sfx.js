'use strict';
(() => {
  const effects = new Set(['tap','tap_big','back','binder','dialog_open','dialog_close','slider']);
  const key = 'kondream_ui_volume';
  const slider = document.getElementById('uiVolume');
  const label = document.getElementById('uiVolumeVal');
  let volume = 55, ctx, master, lastTick = -Infinity;
  const sounds = new Map();
  const playing = new Set();

  function setVolume(value) {
    volume = Math.max(0, Math.min(100, Number(value)));
    if (slider) {
      slider.value = volume;
      slider.style.setProperty('--level', volume + '%');
    }
    if (label) label.textContent = volume + '%';
    if (master) master.gain.setTargetAtTime(volume/100, ctx.currentTime, .006);
  }
  try {
    const saved = localStorage.getItem(key);
    if (saved !== null && Number.isFinite(Number(saved))) volume = Number(saved);
  } catch {}
  setVolume(volume);
  window.addEventListener('storage', e => {
    if (e.key === key) setVolume(e.newValue ?? 55);
  });

  // Decode once per page. Resume audio only in response to a user gesture.
  function init() {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    if (!ctx) {
      ctx = new AC({latencyHint:'interactive'});
      master = ctx.createGain();
      master.gain.value = volume/100;
      master.connect(ctx.destination);
      for (const name of effects) {
        sounds.set(name, fetch('/theme/sfx/'+name+'.wav?v=5')
          .then(r => { if (!r.ok) throw Error(r.status); return r.arrayBuffer(); })
          .then(data => ctx.decodeAudioData(data))
          .catch(err => { console.warn('UI sound',name,err); return null; }));
      }
    }
    if (ctx.state === 'suspended') ctx.resume().catch(()=>{});
  }
  async function play(name) {
    if (!volume || !effects.has(name)) return;
    try {
      init();
      if (!ctx) return;
      const at = performance.now();
      const buffer = await sounds.get(name);
      if (!buffer || !volume || performance.now()-at > 350 || !ctx || ctx.state==='closed') return;
      if (ctx.state === 'suspended') await ctx.resume().catch(()=>{});
      if (!ctx || ctx.state !== 'running' || performance.now()-at > 350) return;
      const src = ctx.createBufferSource();
      src.buffer = buffer;
      src.connect(master);
      if (playing.size >= 4) {
        const first=playing.values().next().value;
        playing.delete(first);
        first.stop();
      }
      playing.add(src);
      src.onended=()=>{playing.delete(src);src.disconnect()};
      src.start();
    } catch (err) { console.warn('UI sound unavailable',err); }
  }
  function unlock(){if(volume)try{init()}catch{}}
  for(const type of ['pointerdown','keydown'])document.addEventListener(type,unlock,{capture:true,once:true});

  for(const dialog of document.querySelectorAll('dialog')){
    const history=dialog.id==='historyDialog';
    dialog.addEventListener('close',()=>{
      play(dialog.dataset.sound || 'dialog_close');
      delete dialog.dataset.sound;
    });
    dialog.addEventListener('cancel',()=>{delete dialog.dataset.sound});
    dialog.querySelector('.dlg-close')?.addEventListener('click',()=>dialog.close());
    // Observe the actual dialog opening, including automatic key prompts.
    new MutationObserver(()=>{
      if(dialog.open)play(history?'binder':'dialog_open');
    }).observe(dialog,{attributes:true,attributeFilter:['open']});
  }
  let selectPointerDownAt = -Infinity, lastSelectTapAt = -Infinity;
  function playSelectTap() {
    const now = performance.now();
    if (now - lastSelectTapAt < 60) return;
    lastSelectTapAt = now;
    play('tap');
  }
  function validSelectTarget(target) {
    const node = target?.closest?.('select,option');
    if (!node || node.disabled || node.hidden) return null;
    const sel = node.tagName === 'SELECT' ? node : node.closest('select');
    return (!sel || sel.disabled || sel.hidden) ? null : node;
  }
  document.addEventListener('pointerdown', e => {
    if (e.button !== 0 || !validSelectTarget(e.target)) return;
    selectPointerDownAt = performance.now();
    playSelectTap();
  }, true);
  document.addEventListener('click',e=>{
    if(validSelectTarget(e.target)){
      if(performance.now()-selectPointerDownAt>=400)playSelectTap();
      return;
    }
    const b=e.target.closest?.('button,a,summary');
    if(!b || b.disabled || b.hidden || b.matches('.dlg-close,#settings,#historyBtn,#historyClose,#characterBtn,#characterApply,#characterCancel,#apply,#send,#start,#stop,.hist-open'))return;
    if(b.matches('#clear'))play('binder');
    else if(b.matches('#forget,#release,.hist-del'))play('back');
    else play('tap');
  },true);
  document.addEventListener('change',e=>{
    if(e.target.matches('input[type=checkbox],input[type=radio]'))play('tap');
    else if(e.target.matches('select')&&performance.now()-selectPointerDownAt>=400)playSelectTap();
  },true);
  document.addEventListener('input',e=>{
    if(!e.target.matches('input[type=range]'))return;
    if(e.target===slider){
      setVolume(slider.value);
    }
    const now=performance.now();
    if(now-lastTick>=65){lastTick=now;play('slider')}
  });
  let lastHoverAt = -Infinity;
  document.addEventListener('pointerover', e => {
    if (e.pointerType && e.pointerType !== 'mouse' && e.pointerType !== 'pen') return;
    const tab = e.target.closest?.('.binder-tabs button.binder-tab');
    if (!tab || tab.disabled || tab.hidden || tab.contains(e.relatedTarget)) return;
    if (document.querySelector('main.booting, dialog[open]')) return;
    const now = performance.now();
    if (now - lastHoverAt >= 55) {
      lastHoverAt = now;
      play('slider');
    }
  });
  window.addEventListener('avatar-touched',()=>play('tap'));
  window.uiSfx={
    play,
    getVolume:()=>volume,
    setVolume(value, persist=false){
      setVolume(value);
      if(persist)try{localStorage.setItem(key,String(volume))}catch{}
    },
  };
})();
