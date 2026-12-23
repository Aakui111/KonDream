const {chromium} = require('playwright');
const {pathToFileURL}=require('node:url');
const path=require('node:path');
const fs=require('node:fs');
(async()=>{
 const folder=path.resolve('outputs/voice_bench/step_sweep_3000_lora');
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--mute-audio']});
 try {
  const page=await browser.newPage({viewport:{width:1150,height:850}});
  const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.goto(pathToFileURL(path.join(folder,'步数对照与盲听.html')).href);
  const count=await page.locator('#stats tr').count();
  if(count!==5)throw Error('Expected 5 result rows: '+count);
  await page.locator('#line').selectOption('long');
  await page.locator('#seed').selectOption('8513');
  await page.locator('#refresh').click();
  const sources=await page.locator('audio').evaluateAll(list=>list.map(x=>x.src));
  for(const url of sources)if(!fs.existsSync(require('node:url').fileURLToPath(url)))throw Error('Missing audio '+url);
  await page.locator('#reveal').click();
  const labels=await page.locator('#blindmap').innerText();
  if(!labels.includes('16步')||!labels.includes('24步'))throw Error(labels);
  await page.locator('#audios audio').first().evaluate(a=>a.load());
  await page.waitForFunction(()=>document.querySelector('#audios audio').readyState>=1);
  await page.screenshot({path:path.join(folder,'试听页预览.png'),fullPage:true});
  await page.setViewportSize({width:390,height:844});
  const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth);
  if(overflow)throw Error('Mobile horizontal overflow');
  if(errors.length)throw Error(JSON.stringify(errors));
  console.log(JSON.stringify({result_rows:count,audio_files:sources.length,revealed:labels,audio_metadata_loaded:true,mobile_overflow:overflow,page_errors:errors}));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
