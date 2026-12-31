'use strict';
(() => {
  const stage = document.getElementById('stage');
  const chat = stage.parentElement.querySelector('.chat');
  let canvas = document.getElementById('avatar');
  const message = document.getElementById('stageMessage');
  const outfit = document.getElementById('outfit');
  const zoomBadge = document.getElementById('zoomBadge');
  const ZOOM_KEY = 'kondream.avatarZoom';
  const ZOOM_MIN = 0.7;
  const ZOOM_MAX = 1.8;
  const FPS_KEY = 'kondream.avatarFps';
  const AA_KEY = 'kondream.avatarAA';
  const OUTFITS_KEY = 'kondream.avatarOutfits';
  const ALLOWED_FPS = new Set([0, 30, 50, 60, 120]);
  let userZoom = 1;
  let zoomHideTimer = null;
  let maxFps = 60;
  let antialiasEnabled = true;
  let savedOutfits = {};
  let rebuilding = false;
  try {
    const saved = Number(localStorage.getItem(ZOOM_KEY));
    if (Number.isFinite(saved) && saved >= ZOOM_MIN && saved <= ZOOM_MAX) userZoom = saved;
    const savedFps = localStorage.getItem(FPS_KEY);
    if (savedFps !== null && ALLOWED_FPS.has(Number(savedFps))) maxFps = Number(savedFps);
    const savedAA = localStorage.getItem(AA_KEY);
    if (savedAA === 'off') antialiasEnabled = false;
    const rawOutfits = JSON.parse(localStorage.getItem(OUTFITS_KEY) || '{}');
    if (rawOutfits && typeof rawOutfits === 'object' && !Array.isArray(rawOutfits)) savedOutfits = rawOutfits;
  } catch {}
  let avatarPrefsTimer = null;
  function syncAvatarPrefs(patch, immediate = false) {
    const send = () => fetch('/v1/prefs', {
      method: 'PUT', keepalive: immediate,
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(patch),
    }).catch(() => {});
    if (immediate) return send();
    clearTimeout(avatarPrefsTimer);
    avatarPrefsTimer = null;
    avatarPrefsTimer = setTimeout(() => { avatarPrefsTimer = null; send(); }, 180);
  }
  let app, model, currentFile, currentChar = 'fubuki', loadToken = 0;
  let voice, timer, pose = 'Idle', holding = false;
  let looking = false, lookTargetX = 0, lookTargetY = 0, lookX = 0, lookY = 0;
  let downX = 0, downY = 0, downAt = 0, lastTapAt = 0;

  function isModelPixelHit(cx, cy) {
    if (!model || !model.width || !model.height) return false;
    const minX = model.x - model.width * 0.5;
    const maxX = model.x + model.width * 0.5;
    if (cx < minX || cx > maxX || cy < model.y || cy > model.y + model.height) return false;
    const gl = app?.renderer?.gl;
    const cr = canvas.getBoundingClientRect();
    if (!gl || !cr.width || !cr.height || !canvas.width || !canvas.height) return true;
    try {
      app.renderer.render(app.stage);
      const sx = canvas.width / cr.width;
      const sy = canvas.height / cr.height;
      const px = Math.round(cx * sx);
      const py = Math.round(canvas.height - 1 - cy * sy);
      const rad = Math.max(2, Math.round(2 * sx));
      const x0 = Math.max(0, px - rad);
      const y0 = Math.max(0, py - rad);
      const x1 = Math.min(canvas.width - 1, px + rad);
      const y1 = Math.min(canvas.height - 1, py + rad);
      const rw = x1 - x0 + 1;
      const rh = y1 - y0 + 1;
      if (rw <= 0 || rh <= 0) return false;
      const pixels = new Uint8Array(rw * rh * 4);
      gl.readPixels(x0, y0, rw, rh, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
      for (let i = 3; i < pixels.length; i += 4) {
        if (pixels[i] >= 24) return true;
      }
      return false;
    } catch {
      return true;
    }
  }

  // Hit zones mapped to model-local coordinates after pixel-level alpha hit testing.
  function hitPartFubuki(dx, my) {
    if (dx <= 0.070 && my >= 0.035 && my < 0.105) return 'ahoge';
    if (dx >= 0.050 && dx <= 0.205 && my >= 0.045 && my < 0.165) return 'ears';
    if (dx <= 0.040 && my >= 0.180 && my < 0.220) return 'mouth';
    if (dx <= 0.125 && my >= 0.090 && my < 0.232) return 'head';
    if (dx <= 0.085 && my >= 0.252 && my < 0.345) return 'chest';
    if (dx <= 0.055 && my >= 0.348 && my < 0.438) return 'navel';
    if (dx >= 0.092 && dx <= 0.320 && my >= 0.240 && my < 0.515) return 'arms';
    if (dx <= 0.155 && my >= 0.438 && my < 0.650) return 'lower';
    if (dx <= 0.145 && my >= 0.225 && my < 0.500) return 'body';
    if (my < 0.232) return dx >= 0.075 ? 'ears' : 'head';
    if (my >= 0.438) return 'lower';
    return dx >= 0.095 ? 'arms' : 'body';
  }

  // Calibrated from all 4 Ookami Mio (00014) Live2D outfits (identical model bounds).
  function hitPartMio(nx, dx, my) {
    // Tall upright wolf ears (no ahoge)
    if (dx <= 0.105 && my >= 0.015 && my < 0.088) return 'ears';
    if (dx >= 0.055 && dx <= 0.115 && my >= 0.088 && my < 0.115) return 'ears';
    // Asymmetric right-side hairpin / hair ornament (cross clip, camellia, star)
    if (nx >= 0.045 && nx <= 0.105 && my >= 0.100 && my < 0.152) return 'hairpin';
    // Mouth & face / head
    if (dx <= 0.036 && my >= 0.180 && my < 0.210) return 'mouth';
    if (dx <= 0.125 && my >= 0.085 && my < 0.215) return 'head';
    // Fluffy black-and-white wolf tail peeking out on the lower-left
    if (nx >= -0.285 && nx < -0.220 && my >= 0.395 && my < 0.545) return 'tail';
    if (nx >= -0.245 && nx < -0.098 && my >= 0.495 && my < 0.568) return 'tail';
    // Chest, midriff/navel, sleeves/arms, skirt/legs
    if (dx <= 0.092 && my >= 0.240 && my < 0.340) return 'chest';
    if (dx <= 0.065 && my >= 0.340 && my < 0.395) return 'navel';
    if (dx >= 0.092 && dx <= 0.275 && my >= 0.265 && my < 0.505) return 'arms';
    if (dx <= 0.165 && my >= 0.395 && my < 0.650) return 'lower';
    if (dx <= 0.145 && my >= 0.215 && my < 0.485) return 'body';
    if (my < 0.215) return dx >= 0.115 ? 'head' : 'ears';
    if (my >= 0.395) return 'lower';
    return dx >= 0.092 ? 'arms' : 'body';
  }

  // Sora 00001: the face sways independently of the torso. Read deformed
  // mesh centers only on taps, in the same normalized space as hitPart().
  function soraAnchor(mesh, fallbackY) {
    const rig = model.internalModel;
    const index = rig.getDrawableIndex(`ArtMesh${mesh}`);
    if (!(index >= 0)) return fallbackY == null ? null : [0, fallbackY];
    const vertices = rig.getDrawableVertices(index);
    if (!vertices?.length) return fallbackY == null ? null : [0, fallbackY];
    let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
    for (let i = 0; i < vertices.length; i += 2) {
      left = Math.min(left, vertices[i]);
      right = Math.max(right, vertices[i]);
      top = Math.min(top, vertices[i + 1]);
      bottom = Math.max(bottom, vertices[i + 1]);
    }
    return [(left + right) / (2 * rig.width) - 0.5, (top + bottom) / (2 * rig.height)];
  }

  function hitPartSora(nx, _dx, my) {
    const outfitId = currentFile?.match(/00001_(\d{3})\.model3/)?.[1];
    const mouthMesh = { '001': 173, '002': 471, '003': 365, '004': 436 }[outfitId];
    if (my < 0.23) {
      const [mx, mouthY] = soraAnchor(mouthMesh || 436, 0.198);
      const x = nx - mx, y = my - mouthY;
      // Screen-right feather, blue rosette, twin star clips, screen-left lace bow.
      if (outfitId === '004') {
        if (x < -0.032 && y > -0.118 && y < -0.044) return 'hairpin';
      } else if (outfitId === '003') {
        if (Math.abs(x) > 0.031 && y > -0.12 && y < -0.048) return 'hairpin';
      } else if (x > 0.028 && y < -0.039) return 'hairpin';
      if (Math.abs(x) <= 0.036 && Math.abs(y) < 0.015) return 'mouth';
      return 'head';
    }
    const [center, torsoY] = soraAnchor(99, 0.288);
    const dx = Math.abs(nx - center), y = my - torsoY + 0.288;
    if (my >= 0.40 && my < 0.54) {
      const rightHand = { '002': 74, '003': 236 }[outfitId] || 114;
      const hand = soraAnchor(nx < center ? 108 : rightHand);
      if (hand && Math.abs(nx - hand[0]) < 0.04 && Math.abs(my - hand[1] - 0.009) < 0.035) return 'arms';
    }
    // Same body zones as Fubuki and Mio, relative to Sora's moving waistline.
    if (y >= 0.245 && y < 0.34 && dx <= 0.085) return 'chest';
    if (y >= 0.34 && y < 0.395 && dx <= 0.06) return 'navel';
    if (y >= 0.395) return 'lower';
    if (y >= 0.245 && dx > 0.085 + Math.max(0, y - 0.32) * 0.31) return 'arms';
    return 'body';
  }

  const CHARACTER_RIGS = {
    sora: { headYRatio: 0.17, hitPart: hitPartSora },
    fubuki: { headYRatio: 0.185, hitPart: (_nx, dx, my) => hitPartFubuki(dx, my) },
    mio: { headYRatio: 0.165, hitPart: hitPartMio },
  };
  const DEFAULT_RIG = { headYRatio: 0.18, hitPart: (_nx, dx, my) => hitPartFubuki(dx, my) };

  function currentRig() {
    return CHARACTER_RIGS[currentChar] || DEFAULT_RIG;
  }

  function hitPart(cx, cy) {
    if (!model || !model.width || !model.height) return null;
    if (!isModelPixelHit(cx, cy)) return null;
    const nx = (cx - model.x) / model.width;
    const dx = Math.abs(nx);
    const my = (cy - model.y) / model.height;
    return currentRig().hitPart(nx, dx, my);
  }

  function updateLookTarget(e) {
    if (model && model.width && model.height) {
      const cr = canvas.getBoundingClientRect();
      if (!cr.width || !cr.height) return;
      const headX = model.x;
      const headYRatio = currentRig().headYRatio;
      const headY = model.y + model.height * headYRatio;
      const span = Math.max(model.width * 0.42, 220);
      const nx = (e.clientX - cr.left - headX) / span;
      const ny = (headY - (e.clientY - cr.top)) / span;
      lookTargetX = Math.max(-1, Math.min(1, nx * 1.15));
      lookTargetY = Math.max(-1, Math.min(1, ny * 1.25));
      return;
    }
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
  function bindCanvasEvents(target) {
    target.addEventListener('pointerdown', e => {
      if (e.button !== 0 && e.pointerType === 'mouse') return;
      looking = true;
      downX = e.clientX;
      downY = e.clientY;
      downAt = performance.now();
      try { target.setPointerCapture(e.pointerId); } catch {}
      updateLookTarget(e);
    });
    target.addEventListener('pointermove', e => {
      if (looking) updateLookTarget(e);
    });
    target.addEventListener('pointerup', e => {
      const elapsed = performance.now() - downAt;
      const dist = Math.hypot(e.clientX - downX, e.clientY - downY);
      stopLooking();
      if (elapsed < 320 && dist < 10 && performance.now() - lastTapAt > 800 && model) {
        const cr = target.getBoundingClientRect();
        if (cr.width && cr.height) {
          const cx = e.clientX - cr.left;
          const cy = e.clientY - cr.top;
          const part = hitPart(cx, cy);
          if (part) {
            lastTapAt = performance.now();
            window.dispatchEvent(new CustomEvent('avatar-touched', {detail: {part}}));
          }
        }
      }
    });
    target.addEventListener('pointercancel', stopLooking);
    target.addEventListener('lostpointercapture', stopLooking);
    target.addEventListener('wheel', e => {
      if (!model || e.ctrlKey || !e.deltaY) return;
      e.preventDefault();
      const dir = e.deltaY < 0 ? 1 : -1;
      const snapped = Math.round((userZoom + dir * 0.05) * 20) / 20;
      setZoom(snapped, true);
    }, { passive: false });
    target.addEventListener('auxclick', e => {
      if (e.button === 1 && model) {
        e.preventDefault();
        setZoom(1, true);
      }
    });
  }
  bindCanvasEvents(canvas);

  function showZoomBadge() {
    if (!zoomBadge) return;
    const pct = Math.round(userZoom * 100);
    zoomBadge.textContent = pct === 100 ? '100%' : `${pct}% · 重置`;
    zoomBadge.classList.add('is-visible');
    clearTimeout(zoomHideTimer);
    zoomHideTimer = setTimeout(() => zoomBadge.classList.remove('is-visible'), 1600);
  }
  function setZoom(next, showHint = true, persistRemote = true) {
    const clamped = Math.round(Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, next)) * 100) / 100;
    userZoom = clamped;
    try { localStorage.setItem(ZOOM_KEY, String(clamped)); } catch {}
    if (persistRemote) syncAvatarPrefs({ avatar_zoom: clamped }, false);
    if (app) layout();
    if (showHint) showZoomBadge();
  }
  zoomBadge?.addEventListener('click', () => setZoom(1, true));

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
    ['smile', /谢谢|早安|晚安|你好|辛苦|辛苦狐|欢迎|早上好|见面|嘿嘿|KONKON|こんばんみぉーん|澪|😊|[！!]/u],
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
  function setPose(next, audio = null, smooth = false, hold = false) {
    clearTimeout(timer);
    voice = audio;
    pose = next;
    holding = next !== 'Idle' && (Boolean(audio) || Boolean(hold));
    animate(smooth);
  }
  function reset(delayMs = 0, smooth = false) {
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
      setPose('Idle', null, Boolean(smooth) && pose !== 'Idle');
    }
  }
  function createApp() {
    PIXI.settings.MIPMAP_TEXTURES = PIXI.MIPMAP_MODES.ON;
    PIXI.settings.ANISOTROPIC_LEVEL = antialiasEnabled ? 16 : 4;
    const nextApp = new PIXI.Application({
      view: canvas,
      backgroundAlpha: 0,
      antialias: antialiasEnabled,
      powerPreference: antialiasEnabled ? 'high-performance' : 'default',
      resolution: antialiasEnabled
        ? Math.min(Math.max(devicePixelRatio || 1, 1.5), 3)
        : Math.min(devicePixelRatio || 1, 2),
    });
    nextApp.ticker.maxFPS = maxFps;
    nextApp.ticker.add(() => model?.update(nextApp.ticker.deltaMS));
    return nextApp;
  }
  async function rebuildRenderer() {
    if (rebuilding || !app || !currentFile) return;
    rebuilding = true;
    try {
      const targetFile = currentFile;
      if (model) {
        model.destroy({texture: true, baseTexture: true});
        model = null;
      }
      app.destroy(false, {children: true, texture: true, baseTexture: true});
      const fresh = document.createElement('canvas');
      fresh.id = 'avatar';
      fresh.setAttribute('aria-label', window.KonDreamTheme?.get?.(currentChar)?.name || 'Live2D');
      canvas.replaceWith(fresh);
      canvas = fresh;
      bindCanvasEvents(canvas);
      app = createApp();
      await load(targetFile);
    } finally {
      rebuilding = false;
    }
  }
  window.avatarView = {
    reset,
    think: () => setPose('think', null, false, true),
    react(text, audio, forcedPose = null) {
      setPose(forcedPose && expressions[forcedPose] ? forcedPose : emotion(text), audio);
      if (!audio) timer = setTimeout(reset, 4000);
    },
    setZoom,
    resetZoom: () => setZoom(1, true),
    getBounds: () => model ? { x: model.x, y: model.y, width: model.width, height: model.height, char: currentChar, file: currentFile } : null,
    getDisplaySettings: () => ({ fps: maxFps, antialias: antialiasEnabled }),
    applyDisplaySettings({ fps, antialias } = {}) {
      const nextFps = ALLOWED_FPS.has(Number(fps)) ? Number(fps) : maxFps;
      const nextAA = typeof antialias === 'boolean' ? antialias : antialiasEnabled;
      try {
        localStorage.setItem(FPS_KEY, String(nextFps));
        localStorage.setItem(AA_KEY, nextAA ? 'on' : 'off');
      } catch {}
      maxFps = nextFps;
      if (app) app.ticker.maxFPS = maxFps;
      if (nextAA !== antialiasEnabled) {
        antialiasEnabled = nextAA;
        rebuildRenderer().catch(console.warn);
      }
    },
    applyPrefs({ fps, antialias, zoom, outfits } = {}) {
      if (fps !== undefined || antialias !== undefined) {
        this.applyDisplaySettings({ fps, antialias });
      }
      if (typeof zoom === 'number' && Number.isFinite(zoom) && zoom >= ZOOM_MIN && zoom <= ZOOM_MAX) {
        setZoom(zoom, false, false);
      }
      if (outfits && typeof outfits === 'object' && !Array.isArray(outfits)) {
        savedOutfits = { ...savedOutfits, ...outfits };
        try { localStorage.setItem(OUTFITS_KEY, JSON.stringify(savedOutfits)); } catch {}
      }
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
    const topMargin = 0.03;
    const legCutoff = 0.62;
    const baseScale = Math.min(w * 3.4 / width, (room * 0.98) / (height * (legCutoff - topMargin)));
    const scale = baseScale * userZoom;
    const scaledHeight = height * scale;
    // Sora's lavender dress ends at the raised center hem, without legs below it.
    const cutoff = currentChar === 'sora' && currentFile?.endsWith('/00001_004.model3.json') ? 0.515 : legCutoff;
    const bottomY = h - scaledHeight * cutoff;
    const topSafeY = inset + room * 0.02 - scaledHeight * topMargin;
    model.scale.set(scale);
    model.position.set(w / 2, Math.max(bottomY, topSafeY));
  }
  async function json(file) {
    const response = await fetch('/avatar/' + file);
    if (!response.ok) throw Error('无法加载 ' + file);
    return response.json();
  }
  async function load(file, isCharSwitch = false) {
    const token = ++loadToken;
    const theme = window.KonDreamTheme?.get?.(currentChar);
    const charName = theme?.name || '角色';
    outfit.disabled = true;
    message.textContent = (model && !isCharSwitch) ? '正在换装…' : `正在加载${charName}…`;
    try {
      const {Moc, Textures, Physics, Expressions} = (await json(file)).FileReferences;
      if (token !== loadToken) return;
      // Compute relative prefix back to live2d/ root so both legacy (models/...) and
      // per-character (<char>/models/...) layouts resolve shared motions/.
      const up = '../'.repeat(Math.max(1, file.split('/').length - 1));
      // The original menu contains commands and bundled speech. Only load gesture files here.
      const Motions = {};
      for (const name of Object.keys(expressions)) {
        const gesture = name === 'Idle' ? 'idle-01_lv03_lp' : name + '-01_lv03';
        const entry = {File:`${up}motions/live2d_mot_${gesture}.motion3.json`};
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
      if (token !== loadToken) {
        next.destroy({texture: true, baseTexture: true});
        return;
      }
      for (const tex of next.textures || []) {
        if (tex?.baseTexture) {
          tex.baseTexture.mipmap = PIXI.MIPMAP_MODES.ON;
          tex.baseTexture.anisotropicLevel = antialiasEnabled ? 16 : 4;
          tex.baseTexture.scaleMode = PIXI.SCALE_MODES.LINEAR;
          tex.baseTexture.update();
        }
      }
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
      const isSwap = Boolean(model) && !isCharSwitch;
      if (model) model.destroy({texture:true, baseTexture:true});
      model = next;
      currentFile = file;
      pose = 'Idle';
      app.stage.addChild(model);
      layout();
      animate();
      message.textContent = '';
      if (isSwap) window.dispatchEvent(new CustomEvent('outfit-changed', {detail: outfit.selectedOptions[0]?.textContent || ''}));
    } catch (error) {
      if (token !== loadToken) return;
      console.warn('Live2D', error);
      if (currentFile && !isCharSwitch) outfit.value = currentFile;
      message.textContent = window.KonDreamTheme?.get?.(currentChar)?.live2dAvailable === false ? '' : '模型加载失败，可切换服装重试。';
    } finally {
      if (token === loadToken) outfit.disabled = false;
    }
  }
  async function loadCharacter(charId) {
    const target = charId || 'fubuki';
    const token = ++loadToken;
    currentChar = target;
    pose = 'Idle';
    holding = false;
    voice = null;
    clearTimeout(timer);
    if (model) {
      model.destroy({texture: true, baseTexture: true});
      model = null;
    }
    currentFile = null;
    outfit.disabled = true;
    const theme = window.KonDreamTheme?.get?.(target);
    if (theme && theme.live2dAvailable === false) {
      message.textContent = '';
      return;
    }
    message.textContent = `正在加载${theme?.name || '角色'}…`;
    try {
      const options = await json('服装配置索引.json?character=' + encodeURIComponent(target));
      if (token !== loadToken) return;
      if (!options.length) {
        message.textContent = '未找到该角色的 Live2D 模型配置。';
        return;
      }
      outfit.replaceChildren(...options.map(item => new Option(item.服装, item.模型配置)));
      const savedPath = savedOutfits[target];
      if (savedPath && options.some(item => item.模型配置 === savedPath)) {
        outfit.value = savedPath;
      }
      outfit.onchange = () => {
        savedOutfits[currentChar] = outfit.value;
        try { localStorage.setItem(OUTFITS_KEY, JSON.stringify(savedOutfits)); } catch {}
        syncAvatarPrefs({ outfits: { [currentChar]: outfit.value } }, true);
        load(outfit.value, false);
      };
      window.dispatchEvent(new CustomEvent('avatar-outfits-ready'));
      await load(outfit.value, true);
    } catch (error) {
      if (token !== loadToken) return;
      console.warn('Live2D', error);
      message.textContent = '模型加载失败，可切换角色重试。';
    }
  }
  async function start() {
    // Resolve saved outfits before choosing the first model, even on a new port.
    const prefs = await window.initialPetPrefs;
    if (prefs) window.avatarView.applyPrefs({
      fps: prefs.live2d_fps, antialias: prefs.live2d_aa,
      zoom: prefs.avatar_zoom, outfits: prefs.outfits,
    });
    app = createApp();
    const observer = new ResizeObserver(layout);
    observer.observe(stage);
    observer.observe(chat);
    window.addEventListener('kondream-character-change', e => {
      const nextId = e.detail?.id || window.KonDreamTheme?.getId?.() || 'fubuki';
      if (nextId !== currentChar) loadCharacter(nextId);
    });
    await loadCharacter(window.KonDreamTheme?.getId?.() || 'fubuki');
  }
  start().catch(error => {
    console.warn('Live2D', error);
    message.textContent = window.KonDreamTheme?.get?.()?.live2dAvailable === false ? '' : '模型未能启动，请检查 WebGL 和模型目录。聊天与朗读仍可用。';
  });
})();
