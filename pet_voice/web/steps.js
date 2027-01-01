'use strict';
window.configureVoiceSteps = function(steps) {
  const engine=document.getElementById('inference');
  let savedEngine='rust', savedSteps='24';
  try{
    const rawEngine=localStorage.getItem('kondream.voiceEngine');
    if(rawEngine==='rust'||rawEngine==='cpu')savedEngine=rawEngine;
    const rawSteps=localStorage.getItem('kondream.voiceSteps');
    if(rawSteps)savedSteps=rawSteps;
  }catch{}
  const presets={
    rust:[['24','24 步'],['40','40 步'],['60','60 步']],
    cpu:[['16','16 步'],['24','24 步'],['40','40 步']],
  };
  function syncSteps(preferred){
    const mode=engine?.value==='cpu'?'cpu':'rust';
    const list=presets[mode];
    const target=preferred??steps.value;
    steps.replaceChildren(...list.map(([v,label])=>new Option(label,v)));
    steps.value=list.some(([v])=>v===target)?target:'24';
  }
  if(engine){
    engine.value=savedEngine;
    engine.addEventListener('change',()=>syncSteps());
  }
  function setEngines(available){
    if(!engine||!available)return;
    const current=engine.value;
    for(const option of [...engine.options])if(!available.includes(option.value))option.remove();
    if(engine.value!==current)syncSteps();
  }
  syncSteps(savedSteps);
  return {engine,syncSteps,setEngines};
};
