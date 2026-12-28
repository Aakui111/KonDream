'use strict';
window.configureVoiceSteps = function(steps) {
  const engine=document.getElementById('inference');
  try{
    localStorage.removeItem('pet-voice-sampling-steps');
    localStorage.removeItem('pet-voice-engine');
  }catch{}
  const verbose=steps.id==='voiceSteps';
  const presets={
    rust:verbose
      ?[['24','24 步 · 均衡清晰，默认推荐'],['40','40 步 · 细节更稳，耗时较长'],['60','60 步 · 极致收敛，耗时最长']]
      :[['24','24 步'],['40','40 步'],['60','60 步']],
    cpu:verbose
      ?[['16','16 步 · 速度快，低延迟'],['24','24 步 · 均衡清晰，默认推荐'],['40','40 步 · 细节更稳，耗时较长']]
      :[['16','16 步'],['24','24 步'],['40','40 步']],
  };
  function syncSteps(preferred){
    const mode=engine?.value==='cpu'?'cpu':'rust';
    const list=presets[mode];
    const target=preferred??steps.value;
    steps.replaceChildren(...list.map(([v,label])=>new Option(label,v)));
    steps.value=list.some(([v])=>v===target)?target:'24';
  }
  if(engine){
    engine.value='rust';
    engine.addEventListener('change',()=>syncSteps());
  }
  syncSteps('24');
  return {engine,syncSteps};
};
