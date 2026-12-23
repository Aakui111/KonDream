'use strict';
(() => {
  const stage = document.getElementById('stage');
  const chat = stage.parentElement.querySelector('.chat');
  const canvas = document.getElementById('avatar');
  const message = document.getElementById('stageMessage');
  const outfit = document.getElementById('outfit');
  let app, model, currentFile;
  let voice, timer, pose = 'Idle', holding = false;
  let looking = false, lookTargetX = 0, lookTargetY = 0, lookX = 0, lookY = 0;
  let downX = 0, downY = 0, downAt = 0, lastTapAt = 0;

  // Hit zones mapped to the visible half-body framing inside #stage canvas.
  function hitPart(nx, ny) {
    const dx = Math.abs(nx - 0.5);
    if (dx <= 0.11 && ny >= 0.02 && ny < 0.145) return 'ahoge';
    if (dx >= 0.08 && dx <= 0.31 && ny >= 0.04 && ny < 0.27) return 'ears';
    if (dx <= 0.06 && ny >= 0.315 && ny < 0.39) return 'mouth';
    if (dx <= 0.19 && ny >= 0.13 && ny < 0.415) return 'head';
    if (dx <= 0.13 && ny >= 0.47 && ny < 0.65) return 'chest';
    if (dx <= 0.085 && ny >= 0.67 && ny < 0.85) return 'navel';
    if (dx >= 0.15 && dx <= 0.47 && ny >= 0.45 && ny < 0.96) return 'arms';
    if (dx <= 0.22 && ny >= 0.85 && ny < 0.99) return 'lower';
    if (dx <= 0.22 && ny >= 0.41 && ny < 0.96) return 'body';
    return null;
  }

  function updateLookTarget(e) {
    const rect = stage.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    // Anchor slightly above center near the character's head/eyes.
    const nx = ((e.clientX - rect.left) / rect.width - 0.5) * 2;
    const ny = (0.38 - (e.clientY - rect.top) / rect.height) * 2;
    lookTargetX = Math.max(-1, Math.min(1, nx * 1.15));
    lookTargetY = Math.max(-1, Math.min(1, ny * 1.25));
  }
  function stopLooking() {
    looking = false;
    lookTargetX = 0;
    lookTargetY = 0;
  }
  canvas.addEventListener('pointerdown', e => {
    if (e.button !== 0 && e.pointerType === 'mouse') return;
    looking = true;
    downX = e.clientX;
    downY = e.clientY;
    downAt = performance.now();
    try { canvas.setPointerCapture(e.pointerId); } catch {}
    updateLookTarget(e);
  });
  canvas.addEventListener('pointermove', e => {
    if (looking) updateLookTarget(e);
  });
  canvas.addEventListener('pointerup', e => {
    const elapsed = performance.now() - downAt;
    const dist = Math.hypot(e.clientX - downX, e.clientY - downY);
    stopLooking();
    if (elapsed < 320 && dist < 10 && performance.now() - lastTapAt > 800 && model) {
      const rect = stage.getBoundingClientRect();
      if (rect.width && rect.height) {
        const nx = (e.clientX - rect.left) / rect.width;
        const ny = (e.clientY - rect.top) / rect.height;
        const part = hitPart(nx, ny);
        if (part) {
          lastTapAt = performance.now();
          window.dispatchEvent(new CustomEvent('avatar-touched', {detail: {part}}));
        }
      }
    }
  });
  canvas.addEventListener('pointercancel', stopLooking);
  canvas.addEventListener('lostpointercapture', stopLooking);

  // Each group uses a silent gesture and an independent expression from the supplied pack.
  const expressions = {
    Idle:'idle', think:'serious', joy:'joy', sad:'sad', anger:'anger', shy:'shy',
    surprise:'surprise', question:'idle', motivate:'smile', doya:'doya', smile:'smile', yes:'idle',
  };
  const rules = [
    ['shy', /害羞|脸红|不好意思|喜欢你|爱你|心动|🥰|💕|❤/u],
    ['anger', /生气|气死|可恶|过分|讨厌|愤怒|气鼓鼓|😡|😤/u],
    ['sad', /难过|不开心|伤心|遗憾|抱歉|对不起|心疼|失落|委屈|哭|😢|😭/u],
    ['surprise', /居然|竟然|惊讶|没想到|天[啊哪呐]|哇|[！!][？?]|[？?][！!]|😲/u],
    ['motivate', /加油|坚持|我相信你|别放弃|你可以的|💪/u],
    ['doya', /当然啦|交给我|得意|厉害吧|没问题|哼哼|FBKing|吹神/],
    ['joy', /哈哈|太好了|好耶|强强好狐|开心|快乐|高兴|恭喜|好棒|太棒|兴奋|😄|😂|🎉/u],
    ['smile', /谢谢|早安|晚安|你好|辛苦|辛苦狐|欢迎|早上好|见面|嘿嘿|KONKON|😊|[！!]/u],
    ['question', /[？?]|好奇|为什么/],
    ['think', /让我想|考虑|思考|分析|也许/],
  ];
  const emotion = text => rules.find(([, pattern]) => pattern.test(text))?.[0] || 'yes';

  function animate(smooth = false) {
    if (!model) return;
    const manager = model.internalModel.motionManager;
    if (!smooth) manager.stopAllMotions();
    // Invalidate a face still loading, even if we are returning to the displayed expression.
    manager.expressionManager.reserveExpressionIndex = -1;
    Promise.all([model.motion(pose, 0, PIXI.live2d.MotionPriority.FORCE),
                 model.expression(expressions[pose])]).catch(console.warn);
  }
  function setPose(next, audio = null, smooth = false) {
    clearTimeout(timer);
    voice = audio;
    pose = next;
    holding = next !== 'Idle' && !!audio;
    animate(smooth);
  }
  function reset(delayMs = 0) {
    clearTimeout(timer);
    voice = null;
    if (delayMs > 0 && pose !== 'Idle') {
      holding = true;
      timer = setTimeout(() => {
        holding = false;
        setPose('Idle', null, true);
      }, delayMs);
    } else {
      holding = false;
      setPose('Idle');
    }
  }
  window.avatarView = {
    reset,
    think: () => setPose('think'),
    react(text, audio, forcedPose = null) {
      setPose(forcedPose && expressions[forcedPose] ? forcedPose : emotion(text), audio);
      if (!audio) timer = setTimeout(reset, 4000);
    },
  };

  const maxMouthOpen = 0.60;
  const silenceFloor = 0.025;

  // A centered filter uses the already decoded speech on both sides of the current
  // sample. At 50 Hz its reach is 40 ms in either direction, with no playback lag.
  function mouthSample(track, i) {
    const level = ((track[i-2] || 0) + 4 * (track[i-1] || 0) + 6 * (track[i] || 0)
                  + 4 * (track[i+1] || 0) + (track[i+2] || 0)) / 16;
    return maxMouthOpen * Math.max(0, Math.min(1, (level - silenceFloor) / (1 - silenceFloor)));
  }

  function mouthAtPlayback() {
    if (!voice || voice.ctx.state !== 'running') return 0;
    const now = voice.ctx.currentTime;
    const clip = voice.clips.find(c => c.start <= now && now < c.end);
    if (!clip?.mouth?.length || !clip.hz) return 0;
    const frame = (now - clip.start) * clip.hz;
    const i = Math.floor(frame), f = frame - i;
    const opening = mouthSample(clip.mouth, i) * (1 - f) + mouthSample(clip.mouth, i + 1) * f;
    // Ease in and out even if a clip starts or ends mid-sound.
    const edge = Math.min(1, (now - clip.start) / 0.04, (clip.end - now) / 0.04);
    return opening * edge * edge * (3 - 2 * edge);
  }
  function layout() {
    const w = stage.clientWidth, h = stage.clientHeight;
    if (!w || !h) return;
    // Draw under the binder, but keep framing and touch zones relative to the stage.
    const drawWidth = stage.parentElement.clientWidth;
    const drawHeight = Math.max(h, chat.offsetTop + chat.offsetHeight);
    canvas.style.width = drawWidth + 'px';
    canvas.style.height = drawHeight + 'px';
    app.renderer.resize(drawWidth, drawHeight);
    if (!model) return;
    const {width, height} = model.internalModel;
    model.anchor.set(.5, 0);
    const inset = w < 620 ? Math.max(0, stage.querySelector('.game-header').offsetHeight - h * .055) : 0;
    const room = h - inset;
    model.scale.set(Math.min(w * 2.2 / width, room * 2.1 / height));
    model.position.set(w / 2, inset + Math.min(0, room * .08 - model.height * .07));
  }
  async function json(file) {
    const response = await fetch('/avatar/' + file);
    if (!response.ok) throw Error('无法加载 ' + file);
    return response.json();
  }
  async function load(file) {
    outfit.disabled = true;
    message.textContent = model ? '正在换装…' : '正在加载白上吹雪…';
    try {
      const {Moc, Textures, Physics, Expressions} = (await json(file)).FileReferences;
      // The original menu contains commands and bundled speech. Only load gesture files here.
      const Motions = {};
      for (const name of Object.keys(expressions)) {
        const gesture = name === 'Idle' ? 'idle-01_lv03_lp' : name + '-01_lv03';
        const entry = {File:`../../motions/live2d_mot_${gesture}.motion3.json`};
        if (name === 'Idle') {
          entry.FadeInTime = 1.2;
          entry.FadeOutTime = 0.8;
        }
        Motions[name] = [entry];
      }
      const faces = [...new Set(Expressions.map(item => item.File))].map(File => ({Name:File.match(/exp_([a-z]+)-01_/)?.[1], File}))
        .filter(item => item.Name);
      const next = await PIXI.live2d.Live2DModel.from({
        url:'/avatar/' + file, Version:3, FileReferences:{Moc, Textures, Physics, Motions, Expressions:faces},
        Groups:[{Target:'Parameter', Name:'EyeBlink', Ids:['ParamEyeLOpen','ParamEyeROpen']}],
      }, {autoInteract:false, autoUpdate:false});
      const rig = next.internalModel;
      const origStartRandomMotion = rig.motionManager.startRandomMotion.bind(rig.motionManager);
      rig.motionManager.startRandomMotion = (group, priority, onFinish, onStart) => {
        if (group === 'Idle' && holding && pose !== 'Idle') return Promise.resolve(false);
        return origStartRandomMotion(group, priority, onFinish, onStart);
      };
      rig.on('beforeModelUpdate', () => {
        const dt = Math.min(0.05, app.ticker.deltaMS / 1000);
        // This pack's idle loop has no blink curves, and some gestures animate the mouth.
        if (rig.motionManager.state.currentGroup === 'Idle' || (holding && rig.motionManager.isFinished())) {
          rig.eyeBlink.updateParameters(rig.coreModel, dt);
        }
        const damp = Math.min(1, dt * (looking ? 11 : 6));
        lookX += (lookTargetX - lookX) * damp;
        lookY += (lookTargetY - lookY) * damp;
        if (Math.abs(lookX) > 0.002 || Math.abs(lookY) > 0.002) {
          const core = rig.coreModel;
          core.addParameterValueById('ParamEyeBallX', lookX * 1.0);
          core.addParameterValueById('ParamEyeBallY', lookY * 0.9);
          core.addParameterValueById('ParamAngleX', lookX * 22);
          core.addParameterValueById('ParamAngleY', lookY * 16);
          core.addParameterValueById('ParamAngleZ', lookX * -4);
          core.addParameterValueById('ParamBodyAngleX', lookX * 6);
        }
        rig.coreModel.setParameterValueById('ParamMouthOpenY', mouthAtPlayback());
      });
      const isSwap = Boolean(model);
      if (model) model.destroy({texture:true, baseTexture:true});
      model = next;
      currentFile = file;
      app.stage.addChild(model);
      layout();
      animate();
      message.textContent = '';
      if (isSwap) window.dispatchEvent(new CustomEvent('outfit-changed', {detail: outfit.selectedOptions[0]?.textContent || ''}));
    } catch (error) {
      console.warn('Live2D', error);
      if (currentFile) outfit.value = currentFile;
      message.textContent = '模型加载失败，可切换服装重试。';
    } finally {
      outfit.disabled = false;
    }
  }
  async function start() {
    app = new PIXI.Application({view:canvas, backgroundAlpha:0, resolution:Math.min(devicePixelRatio, 2)});
    app.ticker.maxFPS = 50;
    app.ticker.add(() => model?.update(app.ticker.deltaMS));
    const observer = new ResizeObserver(layout);
    observer.observe(stage);
    observer.observe(chat);
    const options = await json('服装配置索引.json');
    outfit.replaceChildren(...options.map(item => new Option(item.服装, item.模型配置)));
    outfit.onchange = () => load(outfit.value);
    await load(outfit.value);
  }
  start().catch(error => {
    console.warn('Live2D', error);
    message.textContent = '模型未能启动，请检查 WebGL 和模型目录。聊天与朗读仍可用。';
  });
})();
