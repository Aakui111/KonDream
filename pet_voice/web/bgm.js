'use strict';
(() => {
  const FALLBACK_TRACKS = [
    {id: 'builtin_fubuki_theme', name: '白上吹雪专属主题', source: 'builtin', url: '/theme/bgm/fubuki_theme.ogg'},
    {id: 'builtin_house_noon', name: '吹雪小屋 · 白天', source: 'builtin', url: '/theme/bgm/house_noon.ogg'},
    {id: 'builtin_house_evening', name: '吹雪小屋 · 傍晚', source: 'builtin', url: '/theme/bgm/house_evening.ogg'},
    {id: 'builtin_house_night', name: '吹雪小屋 · 夜晚', source: 'builtin', url: '/theme/bgm/house_night.ogg'},
    {id: 'builtin_harmony_garden_noon', name: 'Harmony Garden · 白天', source: 'builtin', url: '/theme/bgm/harmony_garden_noon.ogg'},
    {id: 'builtin_title_default', name: '标题界面默认（Title）', source: 'builtin', url: '/theme/bgm/title_default.ogg'},
    {id: 'builtin_adv_happy', name: '轻快日常（ADV Happy）', source: 'builtin', url: '/theme/bgm/adv_happy.ogg'},
    {id: 'builtin_adv_chill', name: '悠闲放松（ADV Chill）', source: 'builtin', url: '/theme/bgm/adv_chill.ogg'},
  ];
  const KEYS = {
    enabled: 'kondream_bgm_enabled',
    track: 'kondream_bgm_track',
    volume: 'kondream_bgm_volume',
    mode: 'kondream_bgm_mode',
  };
  const MAX_BYTES = 25 * 1024 * 1024;
  const ALLOWED_EXT = new Set(['.mp3', '.ogg', '.opus', '.wav', '.m4a', '.aac', '.flac', '.webm']);
  const DEFAULT_STATUS = '支持多选导入 MP3/OGG/WAV/M4A/FLAC（最大 25 MB）；点击 ↑↓ 或拖拽可调整播放顺序。';

  const el = id => document.getElementById(id);
  const musicBtn = el('musicBtn');
  const musicDialog = el('musicDialog');
  const musicClose = el('musicClose');
  const musicNowName = el('musicNowName');
  const musicNowBadge = el('musicNowBadge');
  const musicPrev = el('musicPrev');
  const musicNext = el('musicNext');
  const musicCount = el('musicCountLabel');
  const musicVolSlider = el('musicVolume');
  const musicVolVal = el('musicVolumeVal');
  const restoreBtn = el('bgmRestoreBtn');
  const trackListEl = el('bgmTrackList');
  const libraryListEl = el('bgmLibraryList');
  const gameBgmCount = el('gameBgmCount');
  const gameBgmEmpty = el('gameBgmEmpty');
  const emptyEl = el('bgmEmpty');
  const miniEl = el('bgmMini');
  const trackLabel = el('bgmTrackLabel');
  const prevBtn = el('bgmPrev');
  const nextBtn = el('bgmNext');
  const toggleBtn = el('bgmToggle');
  const volBtn = el('bgmVolBtn');
  const volPop = el('bgmVolPop');
  const volWrap = volBtn?.closest('.bgm-vol-wrap') || null;
  const muteBtn = el('bgmMuteBtn');
  const miniVolSlider = el('miniBgmVolume');
  const miniVolVal = el('miniBgmVolumeVal');
  const modeEl = el('bgmMode');
  const playBtn = el('musicPlayBtn');
  const importBtn = el('bgmImportBtn');
  const importFile = el('bgmImportFile');
  const statusEl = el('bgmImportStatus');

  const audio = new Audio();
  audio.preload = 'none';

  let tracks = [...FALLBACK_TRACKS];
  let removedBuiltins = [];
  let hiddenBuiltins = 0;
  let enabled = false;
  let currentId = FALLBACK_TRACKS[0].id;
  let volume = 0.35;
  let lastNonZeroVolume = 0.35;
  let mode = 'single';
  let ducked = false;
  let fadeTimer = null;
  let widthTimer = null;
  let lastLabel = '';
  let waitingGesture = false;
  let uploading = false;
  let dragFromIdx = -1;
  let musicSnapshot = null;
  let musicCommitted = false;
  let pendingDeletes = new Set();
  let pendingRestores = new Set();
  let pendingUploads = [];
  const shuffleHistory = [];

  try {
    enabled = localStorage.getItem(KEYS.enabled) === '1';
    const savedTrack = localStorage.getItem(KEYS.track);
    if (savedTrack) currentId = savedTrack;
    const savedVol = Number(localStorage.getItem(KEYS.volume));
    if (localStorage.getItem(KEYS.volume) !== null && Number.isFinite(savedVol) && savedVol >= 0 && savedVol <= 100) {
      volume = savedVol / 100;
      if (volume > 0) lastNonZeroVolume = volume;
    }
    const savedMode = localStorage.getItem(KEYS.mode);
    if (savedMode === 'single' || savedMode === 'list' || savedMode === 'shuffle') mode = savedMode;
  } catch {}

  function setStatus(text, state = '') {
    if (!statusEl) return;
    statusEl.textContent = text;
    delete statusEl.dataset.error;
    delete statusEl.dataset.success;
    if (state) statusEl.dataset[state] = 'true';
  }

  function currentTrack() {
    return tracks.find(t => t.id === currentId) || tracks[0] || null;
  }

  function targetVolume() {
    return Math.max(0, Math.min(1, ducked ? volume * 0.35 : volume));
  }

  function rampVolume(to, ms = 220) {
    clearInterval(fadeTimer);
    fadeTimer = null;
    const from = audio.volume;
    if (Math.abs(to - from) < 0.005 || ms <= 0) {
      audio.volume = to;
      return;
    }
    const start = performance.now();
    fadeTimer = setInterval(() => {
      const ratio = Math.min(1, (performance.now() - start) / ms);
      audio.volume = from + (to - from) * ratio;
      if (ratio >= 1) {
        clearInterval(fadeTimer);
        fadeTimer = null;
      }
    }, 24);
  }

  function syncVolumeUI() {
    const pct = Math.round(volume * 100);
    const muted = pct <= 0;
    for (const [slider, val] of [[musicVolSlider, musicVolVal], [miniVolSlider, miniVolVal]]) {
      if (slider) {
        slider.value = String(pct);
        slider.style.setProperty('--level', pct + '%');
      }
      if (val) val.textContent = pct + '%';
    }
    for (const btn of [volBtn, muteBtn]) {
      if (btn) btn.classList.toggle('is-muted', muted);
    }
    if (muteBtn) muteBtn.ariaLabel = muted ? '恢复音量' : '静音';
  }

  function setVolPopOpen(open) {
    if (!volPop || !volBtn) return;
    volPop.hidden = !open;
    volBtn.classList.toggle('is-open', open);
    volBtn.setAttribute('aria-expanded', String(open));
  }

  function clearMiniWidth() {
    clearTimeout(widthTimer);
    widthTimer = null;
    if (miniEl) miniEl.style.width = '';
  }

  function setTrackLabel(label, title) {
    if (!trackLabel) return;
    trackLabel.ariaDescription = title;
    const changed = lastLabel !== '' && lastLabel !== label;
    const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (!miniEl || !changed || reduceMotion || miniEl.offsetWidth === 0) {
      lastLabel = label;
      trackLabel.textContent = label;
      return;
    }
    const fromW = miniEl.getBoundingClientRect().width;
    clearMiniWidth();
    lastLabel = label;
    trackLabel.textContent = label;
    const toW = miniEl.getBoundingClientRect().width;
    if (Math.abs(toW - fromW) <= 1) return;
    miniEl.style.width = fromW + 'px';
    void miniEl.offsetWidth;
    miniEl.style.width = toW + 'px';
    const done = () => {
      miniEl.removeEventListener('transitionend', onEnd);
      clearMiniWidth();
    };
    const onEnd = e => { if (e.propertyName === 'width') done(); };
    miniEl.addEventListener('transitionend', onEnd);
    widthTimer = setTimeout(done, 280);
  }

  window.addEventListener('resize', clearMiniWidth);

  // Keep the original playlist ID so existing order and hidden tracks survive.
  let themeUrls = {};
  function resolveTrack(track) {
    const theme = window.KonDreamTheme?.get?.();
    // Swap built-in slots without changing the saved playlist or duplicating a song.
    const url = themeUrls[theme?.id];
    if (url && track?.id === 'builtin_fubuki_theme') {
      return {...track, name: theme.defaultBgmName, url};
    }
    const shared = !url && theme?.defaultBgmTrack;
    if (shared && (track?.id === 'builtin_fubuki_theme' || track?.id === shared)) {
      const id = track.id === shared ? 'builtin_fubuki_theme' : shared;
      // A hidden song still owns its slot. Removing it must not remap the other slot.
      const song = tracks.find(item => item.id === id) || removedBuiltins.find(item => item.id === id);
      if (song) return {...track, name: song.name, url: song.url};
    }
    return track;
  }

  function displayTrackName(track) {
    track = resolveTrack(track);
    if (!track) return '';
    return window.KonDreamTheme?.formatTrackName?.(track) ?? track.name;
  }

  function syncControls() {
    const hasTracks = tracks.length > 0;
    if (!hasTracks) enabled = false;
    const track = currentTrack();
    const trackName = displayTrackName(track);
    const canStep = tracks.length > 1;
    const isPlayingState = hasTracks && enabled && !audio.paused && !audio.ended;
    const actionLabel = !hasTracks
      ? '导入背景音乐'
      : isPlayingState
        ? '暂停背景音乐'
        : '播放背景音乐';
    if (miniEl) {
      miniEl.classList.toggle('is-playing', isPlayingState);
    }
    if (trackLabel) {
      const label = hasTracks && track ? trackName : 'BGM';
      const title = hasTracks && track ? '当前背景音乐：' + trackName : '背景音乐';
      setTrackLabel(label, title);
    }
    if (musicNowName) {
      musicNowName.textContent = hasTracks && track ? trackName : '播放列表为空';
    }
    if (musicNowBadge) {
      musicNowBadge.hidden = !hasTracks || !track;
      if (hasTracks && track) {
        const isCustom = track.source === 'custom';
        musicNowBadge.textContent = isCustom ? '自定义' : '游戏内';
        musicNowBadge.className = 'bgm-src-tag ' + (isCustom ? 'is-custom' : 'is-builtin');
      }
    }
    if (musicCount) {
      musicCount.textContent = tracks.length + ' 首';
    }
    const removedCount = removedBuiltins.length || hiddenBuiltins;
    if (gameBgmCount) {
      gameBgmCount.textContent = removedCount > 0 ? removedCount + ' 首可添加' : '全部已在歌单中';
    }
    if (gameBgmEmpty) {
      gameBgmEmpty.hidden = removedBuiltins.length > 0;
    }
    if (restoreBtn) {
      restoreBtn.hidden = removedCount <= 0;
      restoreBtn.textContent = removedCount > 0
        ? '全部加入歌单（' + removedCount + '）'
        : '全部加入歌单';
    }
    if (emptyEl) emptyEl.hidden = hasTracks;
    for (const btn of [prevBtn, nextBtn, musicPrev, musicNext]) {
      if (btn) btn.disabled = !canStep;
    }
    for (const btn of [toggleBtn, playBtn]) {
      if (!btn) continue;
      btn.disabled = !hasTracks;
      btn.classList.toggle('is-playing', isPlayingState);
      btn.setAttribute('aria-pressed', String(isPlayingState));
      btn.setAttribute('aria-label', actionLabel);
    }
    if (modeEl) modeEl.value = mode;
    audio.loop = mode === 'single';
    syncVolumeUI();
  }

  function savePrefs() {
    try {
      localStorage.setItem(KEYS.enabled, enabled ? '1' : '0');
      localStorage.setItem(KEYS.track, currentId);
      localStorage.setItem(KEYS.volume, String(Math.round(volume * 100)));
      localStorage.setItem(KEYS.mode, mode);
    } catch {}
  }

  let remoteTimer = null;
  function syncRemotePrefs(immediate = false) {
    const send = () => fetch('/v1/prefs', {
      method: 'PUT',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        bgm_mode: mode,
        bgm_volume: Math.round(volume * 100),
        bgm_enabled: enabled,
        bgm_track: currentId,
      }),
    }).catch(() => {});
    clearTimeout(remoteTimer);
    remoteTimer = null;
    if (immediate) return send();
    remoteTimer = setTimeout(() => { remoteTimer = null; send(); }, 180);
  }

  function commitOrder(nextTracks) {
    tracks = nextTracks;
    renderLists();
    syncControls();
    setStatus('已调整顺序，点击右下角「保存」生效。');
  }

  function moveTrack(fromIdx, toIdx) {
    if (fromIdx < 0 || toIdx < 0 || fromIdx >= tracks.length || toIdx >= tracks.length || fromIdx === toIdx) return;
    const next = [...tracks];
    const [moved] = next.splice(fromIdx, 1);
    next.splice(toIdx, 0, moved);
    commitOrder(next);
  }

  function renderLists() {
    if (!trackListEl) return;
    trackListEl.replaceChildren();
    tracks.forEach((t, idx) => {
      const li = document.createElement('li');
      li.className = 'bgm-track-row' + (t.id === currentId ? ' active' : '');
      li.draggable = tracks.length > 1;
      li.dataset.index = String(idx);
      li.addEventListener('dragstart', e => {
        dragFromIdx = idx;
        li.classList.add('is-dragging');
        if (e.dataTransfer) {
          e.dataTransfer.effectAllowed = 'move';
          e.dataTransfer.setData('text/plain', t.id);
        }
      });
      li.addEventListener('dragover', e => {
        if (dragFromIdx < 0 || dragFromIdx === idx) return;
        e.preventDefault();
        li.classList.add('is-dragover');
      });
      li.addEventListener('dragleave', () => li.classList.remove('is-dragover'));
      li.addEventListener('drop', e => {
        e.preventDefault();
        li.classList.remove('is-dragover');
        const from = dragFromIdx;
        dragFromIdx = -1;
        moveTrack(from, idx);
      });
      li.addEventListener('dragend', () => {
        dragFromIdx = -1;
        li.classList.remove('is-dragging');
        trackListEl.querySelectorAll('.is-dragover').forEach(n => n.classList.remove('is-dragover'));
      });

      const grip = document.createElement('span');
      grip.className = 'bgm-grip';
      grip.setAttribute('aria-hidden', 'true');
      grip.ariaDescription = '拖拽调整顺序';
      grip.textContent = '⋮⋮';

      const playItem = document.createElement('button');
      playItem.type = 'button';
      playItem.className = 'bgm-item-btn' + (t.id === currentId ? ' active' : '');
      const shownName = displayTrackName(t);
      playItem.ariaLabel = '播放 ' + shownName;
      const nameSpan = document.createElement('span');
      nameSpan.className = 'bgm-row-name';
      nameSpan.textContent = shownName;
      const badge = document.createElement('em');
      const isCustom = t.source === 'custom';
      badge.className = 'bgm-src-tag ' + (isCustom ? 'is-custom' : 'is-builtin');
      badge.textContent = isCustom ? '自定义' : '游戏内';
      playItem.append(nameSpan, badge);
      playItem.onclick = () => {
        currentId = t.id;
        enabled = true;
        if (!musicDialog?.open) {
          savePrefs();
          syncRemotePrefs(true);
        }
        renderLists();
        playCurrent();
      };

      const orderBtns = document.createElement('div');
      orderBtns.className = 'bgm-row-order';
      const up = document.createElement('button');
      up.type = 'button';
      up.className = 'bgm-move';
      up.textContent = '↑';
      up.disabled = idx === 0;
      up.setAttribute('aria-label', '上移 ' + shownName);
      up.onclick = () => moveTrack(idx, idx - 1);
      const down = document.createElement('button');
      down.type = 'button';
      down.className = 'bgm-move';
      down.textContent = '↓';
      down.disabled = idx === tracks.length - 1;
      down.setAttribute('aria-label', '下移 ' + shownName);
      down.onclick = () => moveTrack(idx, idx + 1);
      orderBtns.append(up, down);

      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'hist-del';
      del.textContent = '删除';
      del.ariaDescription = isCustom ? '永久删除此本地 BGM' : '从播放列表移除（可随时恢复）';
      del.onclick = () => {
        const wasCurrent = currentId === t.id;
        tracks = tracks.filter(x => x.id !== t.id);
        pendingDeletes.add(t.id);
        pendingRestores.delete(t.id);
        if (!isCustom) {
          if (!removedBuiltins.some(x => x.id === t.id)) {
            removedBuiltins = [...removedBuiltins, t];
          }
          hiddenBuiltins = removedBuiltins.length;
        }
        if (wasCurrent) {
          audio.pause();
          audio.removeAttribute('src');
          currentId = tracks[0]?.id || '';
          if (!tracks.length) enabled = false;
          else if (enabled) playCurrent();
        }
        renderLists();
        syncControls();
        setStatus(isCustom
          ? '已标记删除，点击右下角「保存」生效。'
          : '已移至「游戏 BGM」栏，点击右下角「保存」生效。');
      };

      li.append(grip, playItem, orderBtns, del);
      trackListEl.append(li);
    });
    if (libraryListEl) {
      libraryListEl.replaceChildren();
      for (const t of removedBuiltins) {
        const li = document.createElement('li');
        li.className = 'bgm-track-row is-library';
        const info = document.createElement('div');
        info.className = 'bgm-lib-info';
        const shownName = displayTrackName(t);
        const nameSpan = document.createElement('span');
        nameSpan.className = 'bgm-row-name';
        nameSpan.textContent = shownName;
        const badge = document.createElement('em');
        badge.className = 'bgm-src-tag is-builtin';
        badge.textContent = '游戏内';
        info.append(nameSpan, badge);
        const addBtn = document.createElement('button');
        addBtn.type = 'button';
        addBtn.className = 'bgm-add-btn';
        addBtn.textContent = '+ 加入歌单';
        addBtn.onclick = () => {
          removedBuiltins = removedBuiltins.filter(x => x.id !== t.id);
          hiddenBuiltins = removedBuiltins.length;
          if (!tracks.some(x => x.id === t.id)) tracks = [...tracks, t];
          pendingRestores.add(t.id);
          pendingDeletes.delete(t.id);
          if (!currentId && tracks.length) currentId = t.id;
          renderLists();
          syncControls();
          setStatus('已将「' + shownName + '」加入歌单，点击右下角「保存」生效。');
        };
        li.append(info, addBtn);
        libraryListEl.append(li);
      }
    }
  }

  function bindGestureResume() {
    if (waitingGesture) return;
    waitingGesture = true;
    const resume = event => {
      document.removeEventListener('pointerdown', resume, true);
      document.removeEventListener('keydown', resume, true);
      waitingGesture = false;
      if (toggleBtn?.contains(event.target) || playBtn?.contains(event.target)) return;
      if (enabled && audio.paused) playCurrent();
    };
    for (const type of ['pointerdown', 'keydown']) {
      document.addEventListener(type, resume, {capture: true, once: true});
    }
  }

  async function playCurrent() {
    const track = resolveTrack(currentTrack());
    if (!track) return;
    const absUrl = new URL(track.url, location.href).href;
    if (audio.src !== absUrl) {
      audio.src = track.url;
    }
    audio.loop = mode === 'single';
    audio.volume = targetVolume();
    syncControls();
    try {
      await audio.play();
      syncControls();
    } catch (err) {
      if (err?.name === 'AbortError' || audio.src !== absUrl) return;
      if (err && err.name === 'NotAllowedError') {
        bindGestureResume();
      } else {
        enabled = false;
        persistPlayback();
        setStatus('播放失败，请检查音频文件或刷新重试。', 'error');
      }
      syncControls();
    }
  }

  function pauseCurrent() {
    audio.pause();
    syncControls();
  }

  async function openDialog() {
    if (!musicDialog || musicDialog.open) return;
    await refresh();
    musicSnapshot = {
      tracks: tracks.map(t => ({...t})),
      removedBuiltins: removedBuiltins.map(t => ({...t})),
      hiddenBuiltins,
      mode,
      volume,
      currentId,
      enabled,
    };
    musicCommitted = false;
    pendingDeletes = new Set();
    pendingRestores = new Set();
    pendingUploads = [];
    setStatus(DEFAULT_STATUS);
    musicDialog.showModal();
  }

  async function saveMusicDialog() {
    if (musicClose) musicClose.disabled = true;
    try {
      for (const id of pendingDeletes) {
        if (pendingUploads.includes(id)) {
          await fetch('/bgm/' + encodeURIComponent(id), {method: 'DELETE'}).catch(() => {});
          continue;
        }
        const res = await fetch('/bgm/' + encodeURIComponent(id), {method: 'DELETE'});
        if (!res.ok) throw Error('保存删除更改失败，请重试。');
      }
      for (const id of pendingRestores) {
        const res = await fetch('/bgm/add', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({id}),
        });
        if (!res.ok) throw Error('保存游戏 BGM 更改失败，请重试。');
      }
      if (tracks.length) {
        const res = await fetch('/bgm/order', {
          method: 'PUT',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({ids: tracks.map(t => t.id)}),
        });
        if (!res.ok) throw Error('保存播放顺序失败，请重试。');
        const data = await res.json();
        if (Array.isArray(data.items)) tracks = data.items;
        if (Array.isArray(data.removed_builtins)) removedBuiltins = data.removed_builtins;
        hiddenBuiltins = Number(data.hidden_builtins || 0);
      }
      savePrefs();
      await syncRemotePrefs(true);
      musicCommitted = true;
      pendingDeletes.clear();
      pendingRestores.clear();
      pendingUploads = [];
      renderLists();
      syncControls();
      musicDialog?.close();
      window.showSaveToast?.('保存成功');
    } catch (err) {
      setStatus(err.message || '保存失败，请重试。', 'error');
    } finally {
      if (musicClose) musicClose.disabled = false;
    }
  }

  async function revertMusicDialog() {
    const uploadsToClean = [...pendingUploads];
    pendingDeletes.clear();
    pendingRestores.clear();
    pendingUploads = [];
    for (const id of uploadsToClean) {
      fetch('/bgm/' + encodeURIComponent(id), {method: 'DELETE'}).catch(() => {});
    }
    if (musicSnapshot) {
      tracks = musicSnapshot.tracks.map(t => ({...t}));
      removedBuiltins = musicSnapshot.removedBuiltins.map(t => ({...t}));
      hiddenBuiltins = musicSnapshot.hiddenBuiltins;
      mode = musicSnapshot.mode;
      volume = musicSnapshot.volume;
      currentId = musicSnapshot.currentId;
      enabled = musicSnapshot.enabled;
      audio.loop = mode === 'single';
      savePrefs();
      rampVolume(targetVolume(), 80);
      musicSnapshot = null;
      renderLists();
      syncControls();
      if (enabled) playCurrent();
      else pauseCurrent();
    }
  }

  function persistPlayback() {
    if (musicDialog?.open) return;
    savePrefs();
    syncRemotePrefs(true);
  }

  function toggle() {
    if (!tracks.length) {
      openDialog();
      setStatus(DEFAULT_STATUS);
      return;
    }
    enabled = audio.paused || audio.ended;
    persistPlayback();
    if (enabled) playCurrent();
    else pauseCurrent();
  }

  function pickRandomIndex(excludeIdx) {
    if (tracks.length <= 1) return 0;
    const offset = 1 + Math.floor(Math.random() * (tracks.length - 1));
    return (excludeIdx + offset) % tracks.length;
  }

  function stepTrack(delta, autoPlay = true) {
    if (!tracks.length) return;
    const idx = tracks.findIndex(t => t.id === currentId);
    const base = idx >= 0 ? idx : 0;
    let nextIdx = base;
    if (mode === 'shuffle' && tracks.length > 1) {
      if (delta > 0) {
        if (currentId) {
          shuffleHistory.push(currentId);
          if (shuffleHistory.length > 30) shuffleHistory.shift();
        }
        nextIdx = pickRandomIndex(base);
      } else {
        let foundIdx = -1;
        while (shuffleHistory.length && foundIdx < 0) {
          const prevId = shuffleHistory.pop();
          if (prevId !== currentId) {
            foundIdx = tracks.findIndex(t => t.id === prevId);
          }
        }
        nextIdx = foundIdx >= 0 ? foundIdx : pickRandomIndex(base);
      }
    } else {
      nextIdx = (base + delta + tracks.length) % tracks.length;
    }
    currentId = tracks[nextIdx].id;
    if (mode === 'shuffle' && tracks.length === 1) {
      audio.currentTime = 0;
    }
    if (autoPlay) enabled = true;
    persistPlayback();
    renderLists();
    if (enabled && (autoPlay || !audio.paused)) playCurrent();
    else syncControls();
  }

  function playNext() {
    stepTrack(1, enabled);
  }

  async function refresh() {
    try {
      const res = await fetch('/bgm/list');
      if (res.ok) {
        const data = await res.json();
        themeUrls = data.theme_urls ?? Object.fromEntries(
          Object.entries(data).filter(([key]) => key.endsWith('_theme_url'))
            .map(([key, url]) => [key.slice(0, -'_theme_url'.length), url])
        );
        if (Array.isArray(data.items)) {
          tracks = data.items;
        }
        if (Array.isArray(data.removed_builtins)) {
          removedBuiltins = data.removed_builtins;
        }
        if (typeof data.hidden_builtins === 'number') {
          hiddenBuiltins = data.hidden_builtins;
        }
      }
    } catch {}
    if (!tracks.length) {
      currentId = '';
      enabled = false;
    } else if (!tracks.some(t => t.id === currentId)) {
      currentId = tracks[0].id;
    }
    renderLists();
    syncControls();
    if (enabled && !audio.paused && tracks.length) await playCurrent();
  }

  audio.addEventListener('ended', () => {
    if ((mode === 'list' || mode === 'shuffle') && enabled) playNext();
  });
  audio.addEventListener('play', syncControls);
  audio.addEventListener('pause', syncControls);

  if (musicBtn) musicBtn.onclick = openDialog;
  if (musicClose) musicClose.onclick = saveMusicDialog;
  if (musicDialog) {
    const xBtn = musicDialog.querySelector('.dlg-close');
    if (xBtn) xBtn.onclick = () => musicDialog.close();
    musicDialog.addEventListener('click', e => {
      if (e.target === musicDialog) musicDialog.close();
    });
    musicDialog.addEventListener('close', () => {
      if (!musicCommitted) revertMusicDialog();
      musicCommitted = false;
      musicSnapshot = null;
    });
  }
  if (toggleBtn) toggleBtn.onclick = toggle;
  if (prevBtn) prevBtn.onclick = () => stepTrack(-1, true);
  if (nextBtn) nextBtn.onclick = () => stepTrack(1, true);
  if (musicPrev) musicPrev.onclick = () => stepTrack(-1, true);
  if (musicNext) musicNext.onclick = () => stepTrack(1, true);
  if (playBtn) playBtn.onclick = toggle;
  if (restoreBtn) {
    restoreBtn.onclick = () => {
      for (const t of removedBuiltins) {
        if (!tracks.some(x => x.id === t.id)) tracks = [...tracks, t];
        pendingRestores.add(t.id);
        pendingDeletes.delete(t.id);
      }
      removedBuiltins = [];
      hiddenBuiltins = 0;
      if (!currentId && tracks.length) currentId = tracks[0].id;
      renderLists();
      syncControls();
      setStatus('已将全部游戏 BGM 加入歌单，点击右下角「保存」生效。');
    };
  }
  if (modeEl) {
    modeEl.onchange = () => {
      mode = (modeEl.value === 'list' || modeEl.value === 'shuffle') ? modeEl.value : 'single';
      audio.loop = mode === 'single';
      if (!musicDialog?.open) {
        savePrefs();
        syncRemotePrefs(true);
      }
      syncControls();
    };
  }
  for (const slider of [musicVolSlider, miniVolSlider]) {
    if (!slider) continue;
    slider.oninput = () => {
      volume = Math.max(0, Math.min(1, Number(slider.value) / 100));
      if (volume > 0) lastNonZeroVolume = volume;
      syncVolumeUI();
      rampVolume(targetVolume(), 40);
      if (slider === miniVolSlider || !musicDialog?.open) {
        savePrefs();
        syncRemotePrefs(false);
      }
    };
  }
  if (volBtn && volPop) {
    volBtn.onclick = e => {
      e.stopPropagation();
      setVolPopOpen(volPop.hidden);
    };
    volPop.addEventListener('click', e => e.stopPropagation());
    document.addEventListener('click', e => {
      if (!volPop.hidden && !volWrap?.contains(e.target)) setVolPopOpen(false);
    });
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && !volPop.hidden) setVolPopOpen(false);
    });
  }
  if (muteBtn) {
    muteBtn.onclick = () => {
      if (volume > 0) {
        lastNonZeroVolume = volume;
        volume = 0;
      } else {
        volume = lastNonZeroVolume > 0 ? lastNonZeroVolume : 0.35;
      }
      syncVolumeUI();
      rampVolume(targetVolume(), 60);
      savePrefs();
      syncRemotePrefs(true);
    };
  }
  if (importBtn && importFile) {
    importBtn.onclick = () => { if (!uploading) importFile.click(); };
    importFile.onchange = async e => {
      const files = Array.from(e.target.files || []);
      importFile.value = '';
      if (!files.length || uploading) return;
      uploading = true;
      importBtn.disabled = true;
      let added = 0;
      let lastId = '';
      let lastName = '';
      const errors = [];
      try {
        for (let i = 0; i < files.length; i++) {
          const file = files[i];
          const dot = file.name.lastIndexOf('.');
          const ext = dot >= 0 ? file.name.slice(dot).toLowerCase() : '';
          if (!ALLOWED_EXT.has(ext)) {
            errors.push(file.name + '：格式不支持');
            continue;
          }
          if (!file.size || file.size > MAX_BYTES) {
            errors.push(file.name + '：大小超出 25 MB');
            continue;
          }
          setStatus('正在导入（' + (i + 1) + '/' + files.length + '）「' + file.name + '」…');
          try {
            const buf = await file.arrayBuffer();
            const res = await fetch('/bgm/upload', {
              method: 'POST',
              headers: {
                'Content-Type': 'application/octet-stream',
                'X-BGM-Name': encodeURIComponent(file.name),
              },
              body: buf,
            });
            if (res.status === 404 || res.status === 405) {
              throw Error('当前本机服务不支持 BGM 导入，请重启桌宠服务后重试。');
            }
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw Error(typeof data.detail === 'string' ? data.detail : '导入失败');
            added++;
            if (data.id) {
              lastId = data.id;
              if (musicDialog?.open) pendingUploads.push(data.id);
              tracks = [...tracks, data];
            }
            lastName = data.name || file.name;
          } catch (err) {
            errors.push(file.name + '：' + (err.message || '导入失败'));
          }
        }
        if (added > 0) {
          if (lastId) currentId = lastId;
          enabled = true;
          if (!musicDialog?.open) savePrefs();
          renderLists();
          syncControls();
          await playCurrent();
        }
        if (errors.length && added > 0) {
          setStatus('已导入 ' + added + ' 首，失败 ' + errors.length + ' 首（' + errors[0] + '）；点击右下角「保存」生效。', 'error');
        } else if (errors.length) {
          setStatus(errors[0], 'error');
        } else if (added === 1) {
          setStatus('已导入「' + lastName + '」，点击右下角「保存」生效。');
        } else if (added > 1) {
          setStatus('已导入 ' + added + ' 首 BGM，点击右下角「保存」生效。');
        }
      } finally {
        uploading = false;
        importBtn.disabled = false;
      }
    };
  }

  window.bgmPlayer = {
    duck(active) {
      ducked = Boolean(active);
      if (!audio.paused) rampVolume(targetVolume(), ducked ? 180 : 320);
    },
    open: openDialog,
    toggle,
    prev() { stepTrack(-1, true); },
    next() { stepTrack(1, true); },
    play() {
      enabled = true;
      savePrefs();
      return playCurrent();
    },
    pause() {
      enabled = false;
      savePrefs();
      pauseCurrent();
    },
    getVolume: () => volume,
    setVolume(v, persist = false) {
      volume = Math.max(0, Math.min(1, Number(v)));
      syncVolumeUI();
      rampVolume(targetVolume(), 40);
      if (persist) {
        savePrefs();
        syncRemotePrefs(true);
      }
    },
    async applyPrefs(p = {}) {
      await initialLibrary;
      if (p.bgm_mode === 'single' || p.bgm_mode === 'list' || p.bgm_mode === 'shuffle') mode = p.bgm_mode;
      if (typeof p.bgm_volume === 'number' && Number.isFinite(p.bgm_volume) && p.bgm_volume >= 0 && p.bgm_volume <= 100) {
        volume = p.bgm_volume / 100;
        if (volume > 0) lastNonZeroVolume = volume;
      }
      if (typeof p.bgm_track === 'string' && p.bgm_track) currentId = p.bgm_track;
      if (typeof p.bgm_enabled === 'boolean') enabled = p.bgm_enabled;
      savePrefs();
      renderLists();
      syncControls();
      if (enabled && tracks.length) playCurrent();
      else pauseCurrent();
    },
    refresh,
  };

  window.addEventListener('kondream-character-change', () => {
    const track = resolveTrack(currentTrack());
    if (enabled && track && audio.src !== new URL(track.url, location.href).href) playCurrent();
    renderLists();
    syncControls();
  });

  renderLists();
  syncControls();
  const initialLibrary = refresh();
  initialLibrary.then(() => {
    if (enabled) playCurrent();
  });
})();
