document.addEventListener('play',e=>document.querySelectorAll('audio').forEach(a=>{if(a!==e.target)a.pause()}),true);
function show(){
const [seed,steps]=[...document.querySelectorAll('select')].map(s=>s.value);
document.querySelectorAll('section').forEach(s=>s.hidden=!s.textContent.includes('种子 '+seed)||!s.textContent.includes(steps+' 步'));
}
document.onchange=show;show();