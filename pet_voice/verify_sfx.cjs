const {chromium}=require('playwright'),assert=require('node:assert/strict'),path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--mute-audio']});
 try{
 const page=await browser.newPage();page.setDefaultTimeout(8000);
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',r=>{
   const url=new URL(r.request().url()),p=url.pathname;
   if(url.hostname!=='127.0.0.1')return r.abort();
   if(p.startsWith('/live2d/'))return r.fulfill({contentType:'text/javascript',body:''});
   if(p==='/bgm/list')return r.fulfill({json:{items:[]}});
   if(p.startsWith('/chat/')||p.startsWith('/v1/')||p==='/health')return r.fulfill({json:{items:[],configured:true,status:'idle',reply:'测试'}});
   return r.fulfill({path:path.join(__dirname,'web',p==='/'?'chat.html':p==='/studio'?'index.html':p)});
 });
 await page.addInitScript(()=>{
   window.fx=[];
   const orig=AudioBufferSourceNode.prototype.start;
   AudioBufferSourceNode.prototype.start=function(...a){fx.push(Math.round(this.buffer.duration*1000));return orig.apply(this,a)}
 });
 await page.goto('http://127.0.0.1:18989/');
 const check=async(action,min,max)=>{
   const n=await page.evaluate(()=>fx.length);
   await action();await page.waitForFunction(n=>fx.length>n,n);
   await page.waitForTimeout(100);
   const x=await page.evaluate(n=>fx.slice(n),n);console.log(x);
   assert(x.length===1&&x[0]>=min&&x[0]<=max)
 };
 await check(()=>page.click('#settings'),303,307);
 await check(()=>page.keyboard.press('Escape'),98,102);
 await check(()=>page.click('#historyBtn'),353,357);
 await check(()=>page.check('#personalOnly'),68,72);
 await check(()=>page.click('#historyClose'),98,102);
 await check(()=>page.click('.binder-keychain',{force:true}),353,357);
 await check(()=>page.evaluate(()=>window.uiSfx.play('back')),188,192);
 await page.fill('#message','你好');await check(()=>page.press('#message','Enter'),68,72);
 await page.click('#settings');await check(()=>page.press('#uiVolume','ArrowLeft'),88,92);
 await check(()=>page.click('#apply'),68,72);
 await page.click('#settings');await page.press('#uiVolume','Home');
 const n=await page.evaluate(()=>fx.length);
 await page.keyboard.press('Escape');await page.waitForTimeout(200);
 assert.equal(await page.evaluate(()=>fx.length),n);
 assert.equal(await page.inputValue('#uiVolume'),'50');
 assert.equal(await page.inputValue('#volume'),'100');
 await page.goto('http://127.0.0.1:18989/studio');await page.check('#simulate');
 assert.equal(await page.evaluate(()=>fx.length),1);
 assert.deepEqual(errors,[]);console.log('PASS');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
