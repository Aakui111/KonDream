const {chromium}=require('playwright'), assert=require('node:assert/strict');
(async()=>{
const browser=await chromium.launch({channel:'msedge',headless:true,args:['--mute-audio']});
try {
 const p=await browser.newPage();
 p.setDefaultTimeout(90000);
 let n=0;
 const speech=['あさくらつき、また会えたね！今日も一日、お疲れさま。','おはよう！','','こんにちは！'];
 const replies=['浅仓月，又见面啦！今天也辛苦了。','早上好！','中文测试','你好！'];
 await p.route('**/chat/send',r=>{
   const data=r.request().postDataJSON();
   assert.equal(data.language,n===2?'zh':'zh_ja');
   assert(!data.messages.join('').includes('あさくら'));
   return r.fulfill({json:{reply:replies[n],speech:speech[n++]}});
 });
 await p.addInitScript(()=>{
   window.started=[];
   const start=AudioBufferSourceNode.prototype.start;
   AudioBufferSourceNode.prototype.start=function(...a){
     window.started.push({time:performance.now(),before:document.querySelector('#log').innerText});
     return start.apply(this,a);
   };
 });
 const port = Number(process.argv[2] || 8876);
 await p.goto('http://127.0.0.1:'+port+'/');
 if(port===8877)await p.route('**/v1/turns',r=>{
   assert.equal(r.request().postDataJSON().steps,16);
   return r.continue();
 });
 await p.click('#settings');await p.fill('#key','test');await p.click('#apply');
 const send=async()=>{await p.fill('#message','你好');await p.click('#send')};
 await send();await p.getByText('正在准备语音…').waitFor();
 assert(!(await p.innerText('#log')).includes('浅仓月'));
 await p.getByText(replies[0],{exact:true}).waitFor();
 const starts=await p.evaluate(()=>window.started);
 assert.equal(starts.length,2);assert(starts.every(x=>!x.before.includes('浅仓月')));
 assert(!(await p.innerText('#log')).includes('あさくら'));
 await p.click('#stop');
 await p.route('**/v1/turns',r=>r.fulfill({status:503,json:{detail:'测试合成失败'}}));
 await send();await p.getByText(replies[1],{exact:true}).waitFor();assert((await p.innerText('#notice')).includes('重试'));
 await p.uncheck('#jp');await send();await p.getByText(replies[2],{exact:true}).waitFor();
 await p.check('#jp');await p.unroute('**/v1/turns');
 await send();await p.click('#stop');await p.getByText(replies[3],{exact:true}).waitFor();
 assert.equal(await p.evaluate(()=>window.started.length),2);
 console.log('PASS: delayed reveal, two real audio sources, fallback, text-only, cancel');
}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})

