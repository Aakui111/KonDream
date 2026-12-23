// Run against a local pet_voice.server --chat. Only the cloud response is stubbed.
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
(async () => {
  const browser = await chromium.launch({channel:'msedge', args:['--mute-audio','--enable-unsafe-swiftshader']});
  try {
    const p = await browser.newPage({viewport:{width:1280,height:880}});
    const errors = [];
    p.setDefaultTimeout(90000);
    p.on('pageerror', e => errors.push(e.message));
    p.on('response', r => { if (r.status() >= 400 && r.request().method() !== 'DELETE') errors.push(r.url()); });
    let reply = '太好了，今天真开心！';
    await p.route('**/chat/send', r => r.fulfill({json:{reply, speech:r.request().postDataJSON().language==='zh' ? '' : 'あさくらつき、また会えたね！今日も一日、お疲れさま。'}}));
    await p.goto('http://127.0.0.1:' + Number(process.argv[2] || 8876) + '/');
    await p.waitForFunction(() => document.querySelector('#stageMessage').textContent === '', null, {timeout:15000});
    // Sample right when Cubism computes the mesh, before it restores the base pose.
    await p.evaluate(() => {
      window.framesSeen = [];
      const proto = PIXI.live2d.Cubism4InternalModel.prototype;
      const update = proto.update;
      proto.update = function(...args) {
        const manager = this.motionManager, exp = manager.expressionManager;
        this.once('beforeModelUpdate', () => {
          framesSeen.push({mouth:this.coreModel.getParameterValueById('ParamMouthOpenY'),
            group:manager.state.currentGroup, file:this.settings.moc,
            face:exp.definitions[exp.expressions.indexOf(exp.currentExpression)]?.Name,
            time:playback?.ctx?.currentTime});
        });
        return update.apply(this, args);
      };
    });
    for (const file of await p.locator('#outfit option').evaluateAll(opts => opts.map(o => o.value))) {
      await p.selectOption('#outfit', file);
      await p.waitForFunction(f => framesSeen.at(-1)?.file === f && framesSeen.at(-1)?.group==='Idle', file.split('/').pop().replace('.model3.json','.moc3'), {timeout:12000});
    }
    await p.click('#settings'); await p.fill('#key','test'); await p.click('#apply');
    const send = async () => {await p.fill('#message','你好呀'); await p.click('#send')};
    await send();
    await p.getByText(reply,{exact:true}).waitFor();
    await p.waitForFunction(() => framesSeen.some(f => f.group==='joy' && f.face==='joy' && f.mouth>.1),null,{timeout:6000});
    if (process.argv[3]) await p.screenshot({path:process.argv[3]});
    await p.locator('#stop').waitFor({state:'hidden',timeout:12000});
    const frames = await p.evaluate(() => framesSeen.filter(f => f.time !== undefined));
    assert(new Set(frames.map(f=>f.mouth.toFixed(2))).size>8);
    assert(frames.every(f => f.mouth >= 0 && f.mouth <= 0.60001), 'mouth outside the tuned range');
    assert(frames.some(f=>f.time>3.5 && f.mouth>.15), 'no second clip');
    console.log('Live2D voice frames:',frames.length,'peak:',Math.max(...frames.map(f=>f.mouth)));
    await p.waitForFunction(()=>framesSeen.at(-1)?.group==='Idle' && framesSeen.at(-1).mouth===0);
    await p.evaluate(()=>framesSeen.length=0);
    await p.locator('#log button').last().click();
    await p.waitForFunction(()=>framesSeen.some(f=>f.mouth>.1));
    await p.click('#stop');
    await p.waitForFunction(()=>framesSeen.at(-1)?.group==='Idle' && framesSeen.at(-1).mouth===0);
    await p.setViewportSize({width:390,height:820});
    await p.uncheck('#jp');
    reply = '对不起，听起来真让人难过。';
    await send();
    await p.waitForFunction(()=>framesSeen.at(-1)?.group==='sad' && framesSeen.at(-1).face==='sad',null,{timeout:5000});
    assert.equal(await p.evaluate(()=>framesSeen.at(-1).mouth),0);
    assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth),390);
    await p.click('#clear');
    await p.waitForFunction(()=>framesSeen.at(-1)?.face==='idle');
    assert.deepEqual(errors,[]);
    await p.route('**/avatar/**/*.moc3', r => r.abort());
    await p.reload();
    await p.getByText(/模型加载失败/).waitFor({timeout:10000});
    await p.locator('#log button').click();
    await p.getByText('正在朗读',{exact:true}).waitFor();
    await p.click('#stop');
    await p.click('#settings'); await p.fill('#key','test'); await p.click('#apply');
    await p.uncheck('#jp'); await send();
    await p.getByText(reply,{exact:true}).waitFor();
    assert.deepEqual(errors,[]);
    console.log('PASS: costumes, reply gestures and expressions, speech, second clip, replay, stop, narrow layout, text only and reset');
  } finally {await browser.close()}
})().catch(e => {console.error(e);process.exitCode=1});
