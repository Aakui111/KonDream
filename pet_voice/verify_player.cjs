// Isolated, muted regression test of the local page. No desktop or user profile access.
const { chromium } = require('playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');

async function run() {
  const out = path.join(__dirname, '../outputs/voice_bench');
  fs.mkdirSync(out,{recursive:true});
  const browser = await chromium.launch({
    headless:true, channel:'msedge', args:['--mute-audio','--disable-gpu']
  });
  try {
    const page = await browser.newPage({ viewport:{width:1280,height:890}, locale:'zh-CN' });
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    page.on('console', msg => { if (msg.type()==='error') errors.push(msg.text()); });
    page.setDefaultTimeout(13000);
    const base = 'http://127.0.0.1:' + (process.argv[2] || 8876);
    await page.route('**/*', route => {
      const url = route.request().url();
      if (url.startsWith(base+'/') || url.startsWith('blob:')) return route.continue();
      return route.abort();
    });
    await page.goto(base+'/studio');
    const visible = text => page.getByText(text, {exact:true}).waitFor();
    const screenshot = name => page.screenshot({path:path.join(out,name+'.png'),fullPage:true});
    const checkWidth = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
    try {
      await visible('引擎就绪');
      assert(await checkWidth());
      await page.fill('#seed','3000');
      await page.click('#start');
      await page.waitForFunction(() => document.querySelectorAll('#results li').length===3 &&
        document.querySelector('#mouth').value > .05);
      await screenshot('player');
      console.log('first segment', await page.textContent('#first'));
      const result = page.waitForEvent('download');
      await page.click('#save');
      const download = await result;
      const wav = fs.readFileSync(await download.path());
      assert.equal(wav.toString('ascii',0,4),'RIFF');
      assert.equal(wav.readUInt32LE(4),wav.length-8);
      assert.equal(wav.readUInt32LE(40),wav.length-44);
      assert.equal(wav.readUInt32LE(24),48000);
      const seconds = (wav.length-44)/96000;
      assert.equal(seconds.toFixed(2)+' s',await page.textContent('#duration'));
      await download.saveAs(path.join(out,'conversation.wav'));
      await page.keyboard.press('Escape');
      await visible('已打断');
      assert.equal(await page.textContent('#amount'),'0.00');
      await page.click('#results button');
      await page.waitForFunction(() => document.querySelector('#mouth').value>0);
      await page.click('#stop');
      await page.setViewportSize({width:390,height:854});
      await page.check('#simulate');
      await page.click('#emotions label:nth-child(3)');
      await page.fill('#line','おかえり！今日も一日、お疲れさま。');
      await page.click('#start');
      await page.waitForFunction(() => document.querySelectorAll('#results li').length===2);
      assert(await checkWidth());
      await screenshot('mobile');
      await visible('播放完毕');
      await page.click('.example button:nth-of-type(1)');
      await page.waitForFunction(() => document.querySelector('#results').textContent.includes('缓存'));
      await visible('播放完毕');
      assert.equal(await page.textContent('#error'),'');
      assert.deepEqual(errors,[]);
      console.log('Playback, stop, replay, WAV export, incremental input, mobile width and cache passed.');
    } catch(e) {
      console.log(await page.locator('body').innerText(),errors);
      await screenshot('player-test-failure');
      throw e;
    }
  } finally {
    await browser.close();
  }
}
run().catch(err => { console.error(err);process.exitCode=1; });
