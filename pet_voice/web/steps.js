'use strict';
window.configureVoiceSteps = function(steps) {
  const engine=document.getElementById('inference');
  try{
    localStorage.removeItem('pet-voice-sampling-steps');
    localStorage.removeItem('pet-voice-engine');
  }catch{}
  steps.value='24';
  if(engine)engine.value='rust';
  return {engine};
};
