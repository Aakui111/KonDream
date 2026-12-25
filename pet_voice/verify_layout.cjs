const {chromium}=require('playwright'),assert=require('node:assert/strict'),path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--mute-audio','--enable-unsafe-swiftshader']});
 try{
 const page=await browser.newPage();page.setDefaultTimeout(8000);
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 page.on('requestfailed',r=>{if(r.url().includes('/theme/game/'))errors.push(r.url())});
 await page.route('**/*',r=>{
   const url=new URL(r.request().url()),p=url.pathname;
   if(url.hostname!=='127.0.0.1')return r.abort();

   if(p==='/bgm/list')return r.fulfill({json:{items:[
     {id:'builtin_fubuki_theme',name:'白上吹雪专属主题',source:'builtin',url:'/theme/bgm/fubuki_theme.ogg'},
     {id:'builtin_house_noon',name:'吹雪小屋 · 白天',source:'builtin',url:'/theme/bgm/house_noon.ogg'}
   ]}});
   if(p.startsWith('/chat/')||p.startsWith('/v1/')||p==='/health')return r.fulfill({json:{items:[],configured:true,status:'idle',reply:'测试'}});
   return r.fulfill({path:path.join(__dirname,'web',p==='/'?'chat.html':p==='/studio'?'index.html':p)});
 });
const fs=require('fs');
const opts=fs.readdirSync('live2d/models',{recursive:true}).filter(f=>f.endsWith('.model3.json')).sort((a,b)=>path.basename(a).localeCompare(path.basename(b))).map((f,i)=>({服装:['默认','浓香金桂','梦幻之露','1UP运动风情'][i],模型配置:'models/'+f.replaceAll('\\','/')}));
await page.route('**/live2d/**',r=>r.fulfill({path:path.join(__dirname,'web',new URL(r.request().url()).pathname)}));
await page.route('**/avatar/**',r=>{let f=decodeURIComponent(new URL(r.request().url()).pathname.slice(8));return f.endsWith('索引.json')?r.fulfill({json:opts}):r.fulfill({path:path.resolve('live2d',f)})});
async function checkPicker(id, width){
 const menu=page.locator('#'+id);
 if(!await menu.evaluate(e=>CSS.supports('appearance:base-select')))return;
 assert.equal(await menu.evaluate(e=>getComputedStyle(e).appearance),'base-select');
 await menu.click();
 await page.waitForSelector('#'+id+':open');
 const rect=await menu.locator('option:checked').boundingBox();
 assert(rect && rect.x>=0 && rect.x+rect.width<=width+1,id+' option bounds '+JSON.stringify(rect));
 if(width===390){
   const screen=new URL(page.url()).pathname==='/studio'?'studio':'chat';
   await page.screenshot({path:'outputs/界面改版/'+screen+'-picker-'+id+'.png'});
 }
 await page.keyboard.press('Escape');
 await page.waitForSelector('#'+id+':open',{state:'detached'});
}
for(let t of ['chat','studio']){
await page.setViewportSize({width:1440,height:900});await page.goto('http://127.0.0.1:18989/'+(t==='chat'?'':'studio'));
if(t==='chat'){await page.waitForFunction(()=>!document.querySelector('main').classList.contains('booting')&&!document.querySelector('#stageMessage').textContent,null,{timeout:18000});for(const selector of ['.stage-hud-left','.stage-memory-tag','.stage-sig','.stage-bottom-nav','#focusChat'])assert.equal(await page.locator(selector).count(),0,selector)}
if(t==='chat'){
 const keychain=page.locator('.binder-keychain');
 assert.equal(await keychain.getAttribute('role'),'button');
 assert.equal(await keychain.getAttribute('tabindex'),'0');
 const strap=keychain.locator('.kc-strap');
 const idle=await strap.evaluateHandle(e=>e.getAnimations().find(a=>a.animationName==='strap-sway'));
 for(const key of ['Enter','Space']){
   await keychain.press(key);
   assert(await strap.evaluate((e,idle)=>e.getAnimations().includes(idle) && e.getAnimations().some(a=>a.animationName==='strap-jiggle'),idle));
   await page.waitForFunction(()=>getComputedStyle(document.querySelector('.kc-strap')).animationName==='strap-sway');
   assert(await strap.evaluate((e,idle)=>e.getAnimations().includes(idle),idle),'轻摆动画不应重启');
 }
 await idle.dispose();
 await keychain.blur();
}
for(let [width,height,name] of [[1440,900,'wide'],[1024,700],[768,640],[390,820,'narrow'],[320,660]]){
await page.setViewportSize({width,height});await page.waitForTimeout(400);const overflow=await page.evaluate(()=>Array.from(document.querySelectorAll('main,.binder-tabs,.binder-content,.bar,body,header,.edit,.monitor,.clips')).filter(a=>a.scrollWidth>a.clientWidth+1).map(a=>[a.className,a.scrollWidth-a.clientWidth]));assert.deepEqual(overflow,[],t+width);console.log(t,width);
if(t==='chat'){
 const overlap=await page.evaluate(()=>{
   const canvas=document.querySelector('#avatar'),box=canvas.getBoundingClientRect();
   const chat=document.querySelector('.chat'),log=document.querySelector('#log').getBoundingClientRect();
   const x=log.left+10,y=log.top+10;
   return [box.right>=log.right-1 && box.bottom>=log.bottom-1,
     canvas.width>=box.width-1 && canvas.height>=box.height-1,
     chat.contains(document.elementFromPoint(x,y))];
 });
 assert.deepEqual(overlap,[true,true,true],'Live2D 画布应延伸到聊天框后方，聊天框优先响应点击 '+width);
 const rightGap=await page.locator('.binder-tabs').evaluate(nav=>
   nav.getBoundingClientRect().right-parseFloat(getComputedStyle(nav).paddingRight)-nav.lastElementChild.getBoundingClientRect().right);
 assert(Math.abs(rightGap)<1,'页签应靠右 '+width);
 const charm=page.locator('.kc-charm'),strap=page.locator('.kc-strap');
 const ring=page.locator('.kc-ring'),anchor=await ring.boundingBox();
 const box=await charm.boundingBox();
 assert(box.x>=0 && box.x+box.width<=width,'挂饰被裁切 '+width);
 const clickCharm=async()=>{
   const {x,y,width:w,height:h}=await charm.boundingBox();
   await page.mouse.click(x+w/2,y+h/2);
 };
 await clickCharm();
 const jiggle=e=>e.getAnimations().find(a=>a.animationName==='strap-jiggle');
 const first=await strap.evaluateHandle(jiggle);
 assert(await first.evaluate(a=>!!a),'点击应触发挂饰晃动');
 if(name){
   await clickCharm();
   assert(await strap.evaluate((e,old)=>e.getAnimations().some(a=>a.animationName==='strap-jiggle' && a!==old),first));
 }
 await first.dispose();
 await page.waitForTimeout(120);
 assert.deepEqual(await ring.boundingBox(),anchor,'摆动时固定环应留在书脊上');
 await page.waitForFunction(()=>getComputedStyle(document.querySelector('.kc-strap')).animationName==='strap-sway');
 await page.locator('.binder-keychain').blur();
}
if(name)await page.screenshot({path:'outputs/界面改版/'+t+'-'+name+'.png',fullPage:t==='studio'});
if(t==='studio'&&(name||width===320)){for(const id of ['inference','steps'])await checkPicker(id,width)}
if(t==='chat'&&(name||width===320)){
 await checkPicker('outfit',width);
 await page.locator('#message').focus();assert(await page.locator('#message').evaluate(e=>e===document.activeElement));
 for(let id of ['settings','historyBtn']){
   await page.click('#'+id);
   const dialog=page.locator('dialog[open]');
   await dialog.waitFor();
   assert(await dialog.evaluate(d=>[d,d.querySelector('.dlg-body')].every(e=>e.scrollWidth<=e.clientWidth+1)),id+' overflow');
   if(id==='settings'){
     for(const control of ['choice','inference','voiceSteps'])await checkPicker(control,width);
     await dialog.locator('.dlg-body').evaluate(e=>e.scrollTop=0);
   }
   if(name)await dialog.screenshot({path:'outputs/界面改版/'+id+'-'+name+'.png',animations:'disabled'});
   await page.keyboard.press('Escape');
 }
 await page.evaluate(()=>document.querySelector('main').scrollTop=0);
}
}if(t==='chat'){
 await page.route('**/chat/history',r=>r.fulfill({json:{items:Array.from({length:20},(_,id)=>({id,title:'长对话标题'.repeat(15),count:10,updated_at:1700000000}))}}));
 await page.route('**/chat/memory',r=>r.fulfill({json:{items:[{id:1,text:'LongMemory'.repeat(25)}]}}));
 await page.click('#historyBtn');
 await page.locator('#historyList li').last().waitFor();
 assert(await page.locator('#historyDialog .dlg-body').evaluate(e=>e.scrollHeight>e.clientHeight && e.scrollWidth<=e.clientWidth+1));
 await page.locator('#memoryList li').scrollIntoViewIfNeeded();
 assert(await page.locator('#historyClose').evaluate(e=>e.getBoundingClientRect().bottom<=innerHeight));
 await page.click('#historyClose');
 const calls=[],saved=[];
 await page.route('**/chat/memory/import',r=>{
   calls.push(r.request().postDataJSON());
   return r.fulfill({json:{draft:'喜欢蓝色'}});
 });
 await page.route('**/chat/memory/confirm',r=>{
   saved.push(r.request().postDataJSON());return r.fulfill({json:{id:'m_test'}});
 });
 await page.click('#historyBtn');
 const pick=page.locator('#memoryImportFile'),build=page.locator('#memoryImportBuild');
 await pick.setInputFiles({name:'介绍.txt',mimeType:'text/plain',buffer:Buffer.from('我喜欢蓝色。\n喜欢画画。')});
 await page.click('#importLocal');
 assert.equal(await page.inputValue('#importDraft'),'我喜欢蓝色。\n喜欢画画。');
 assert.equal(calls.length,0);
 await pick.setInputFiles({name:'聊天记录.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify([{role:'user',text:'蓝色'},{role:'assistant',content:'回复'}]))});
 await page.waitForFunction(()=>document.querySelector('#importSpeaker').value==='user');
 assert.equal(calls.length,0);
 await build.click();await page.locator('#importDraft').waitFor();
 assert.deepEqual(calls[0].messages,['蓝色']);
 assert.equal(saved.length,0);
 await page.fill('#importSource','昵称：测试\n爱好：画画');
 await page.check('#personalOnly');await page.click('#importLocal');
 assert.equal(await page.inputValue('#importDraft'),'昵称：测试\n爱好：画画');
 await page.uncheck('#personalOnly');
 await page.fill('#importSource','2026-12-01 10:00:00 甲(123)\n其他人\n2026-12-01 10:01:00 乙(456)\n自己的话');
 await page.selectOption('#importSpeaker','乙(456)');
 assert.equal(await page.textContent('#importPreview pre'),'自己的话');
 await page.fill('#importSource','甲：其他人\n乙：'+'喜欢'.repeat(4500)+'\n甲：排除');
 assert(await build.isDisabled());
 await page.selectOption('#importSpeaker','乙');
 await build.click();await page.locator('#importDraft').waitFor();
 assert(calls.length>2);
 assert(calls.every(c=>Buffer.byteLength(JSON.stringify(c))<=16384));
 assert.equal(calls.slice(1).flatMap(c=>c.messages).join(''),'喜欢'.repeat(4500));
 assert.equal(calls.at(-1).draft,'喜欢蓝色');
 await page.fill('#importDraft','喜欢浅蓝色');await page.click('#importSave');
 await page.waitForSelector('#memoryImportStatus[data-success]');
 assert.deepEqual(saved,[{text:'喜欢浅蓝色',target:'user'}]);
 await page.click('#importTargetFubuki');
 assert.equal(await page.getAttribute('#importTargetFubuki','aria-selected'),'true');
 await page.check('#personalOnly');
 await page.fill('#importSource','白上吹雪喜欢玉米');
 await page.click('#importLocal');await page.locator('#importDraft').waitFor();
 await page.click('#importSave');
 await page.waitForSelector('#memoryImportStatus[data-success]');
 assert.deepEqual(saved,[{text:'喜欢浅蓝色',target:'user'},{text:'白上吹雪喜欢玉米',target:'fubuki'}]);
 assert(await page.locator('#historyDialog .dlg-body').evaluate(e=>e.scrollWidth<=e.clientWidth+1),'导入区域横向溢出');
 await page.click('#historyClose');
 await page.selectOption('#outfit',{index:1});await page.waitForFunction(()=>!document.querySelector('#outfit').disabled);assert.equal(await page.locator('#outfit').inputValue(),opts[1].模型配置);console.log('换装',await page.locator('#outfit').inputValue(),await page.locator('#stageMessage').innerText())}
}console.log(errors);assert.deepEqual(errors,[]);
}finally{await browser.close()}})().catch(e=>{console.error(e);process.exitCode=1})
