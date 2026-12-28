'use strict';
const el=id=>document.getElementById(id), dialog=document.querySelector('dialog');
let historyText=[], transcript=[], conversationId=newConversationId(), configured=false, providerConfig={deepseek:false,gemini:false}, providerEnv={deepseek:false,gemini:false}, providerSaved={deepseek:false,gemini:false}, busy=false, modelWarming=false, playback=null;
function newConversationId(){return 'c_'+Date.now().toString(36)+'_'+Math.random().toString(36).slice(2,8)}
async function saveTranscript(keyHeader,key){
  if(!transcript.length)return;
  try{
    await fetch('/chat/history/'+conversationId,{
      method:'PUT',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({messages:transcript}),
    });
    if(transcript.length>=20&&transcript.length%20===0){
      const headers={'Content-Type':'application/json'};
      if(key&&keyHeader)headers[keyHeader]=key;
      fetch('/chat/memory/summarize',{
        method:'POST',
        headers,
        body:JSON.stringify({conv_id:conversationId,model:el('choice').value,messages:transcript}),
      }).catch(()=>{});
    }
  }catch{}
}
function renderConversation(conv){
  stop();window.avatarView?.reset();
  conversationId=conv.id;
  transcript=Array.isArray(conv.messages)?conv.messages:[];
  historyText=transcript.map(m=>m.text).slice(-6);
  el('log').replaceChildren();
  for(const m of transcript){
    add(m.text,m.role==='user',m.role==='pet'?(m.speech||false):false);
  }
  notice('');
}
async function loadLatestHistory(){
  try{
    const res=await fetch('/chat/history');
    if(!res.ok)return false;
    const data=await res.json();
    const first=data.items?.[0];
    if(!first)return false;
    const detail=await fetch('/chat/history/'+first.id);
    if(!detail.ok)return false;
    const conv=await detail.json();
    if(!conv.messages?.length)return false;
    renderConversation(conv);
    return true;
  }catch{return false}
}
function formatTime(ts){
  if(!ts)return '';
  const d=new Date(ts*1000);
  return `${d.getMonth()+1}/${d.getDate()} ${String(d.getHours()).padStart(2,'0')}:${String(d.getMinutes()).padStart(2,'0')}`;
}
const IMPORT_ROLE_NAMES={user:'user',human:'user',you:'user',me:'user',用户:'user',assistant:'pet',model:'pet',pet:'pet',ai:'pet',白上:'pet',狐:'pet',宠物:'pet'};
function importedRole(value){
  const key=String(value??'').trim().toLowerCase();
  return Object.hasOwn(IMPORT_ROLE_NAMES,key)?IMPORT_ROLE_NAMES[key]:null;
}
function importedText(value){
  if(typeof value==='string')return value;
  if(Array.isArray(value))return value.map(importedText).filter(Boolean).join('\n');
  if(!value||typeof value!=='object')return '';
  if(Array.isArray(value.parts))return value.parts.map(part=>typeof part==='string'?part:importedText(part?.text??part)).filter(Boolean).join('\n');
  for(const key of ['text','content','body']){
    if(value[key]!==undefined){const text=importedText(value[key]);if(text)return text}
  }
  return '';
}
function parseImport(source,format){
  const speakers=new Map();
  function add(name,text){
    name=String(name??'').trim();text=text.trim();
    if(!name||!text)return;
    if(!speakers.has(name))speakers.set(name,[]);
    speakers.get(name).push(text);
  }
  function record(value){
    if(!value||typeof value!=='object')return;
    if(Array.isArray(value))return value.forEach(record);
    if(value.mapping){
      const path=[],seen=new Set();
      for(let id=value.current_node;id&&value.mapping[id]&&!seen.has(id);id=value.mapping[id].parent){
        seen.add(id);path.push(value.mapping[id]);
      }
      (path.length?path.reverse():Object.values(value.mapping)).forEach(node=>record(node?.message));
      return;
    }
    if(Array.isArray(value.messages))return record(value.messages);
    const m=typeof value.message==='object'&&value.message||value;
    const role=m.role??m.author?.role;
    if(/^(system|developer|tool)$/i.test(role)||m.metadata?.is_visually_hidden_from_conversation)return;
    const sender=m.sender?.nickname??m.sender?.name??m.sender??m.from??m.author?.name??role;
    if(typeof sender==='string')add(sender,importedText(m.text??m.content??m.body??m.message));
  }
  source=source.trim();
  if(!source)return speakers;
  if(format==='json'||format==='jsonl'||(!format&&/^(\{|\[\s*\{)/.test(source))){
    try{
      if(format==='jsonl')source.split(/\r?\n/).filter(line=>line.trim()).forEach(line=>record(JSON.parse(line)));
      else record(JSON.parse(source));
    }catch{throw Error('JSON 格式有误，请检查文件。')}
    if(!speakers.size)throw Error('未找到带发言人和正文的消息。');
    return speakers;
  }
  // QQ exports put the sender after a date and time, above the message.
  const header=/^\[?\d{4}[-/.]\d{1,2}[-/.]\d{1,2}\s+\d{1,2}:\d{2}(?::\d{2})?\]?\s+(.+)$/;
  const lines=source.split(/\r?\n/),qq=lines.some(line=>header.test(line.trim()));
  let name='',body=[];
  for(const raw of lines){
    const line=raw.trim();
    const match=qq?line.match(header):line.match(/^([^：:\n]{1,80})[：:]\s*(.*)$/);
    if(match){
      add(name,body.join('\n'));
      name=match[1];body=[match[2]||''];
    }else if(name)body.push(raw);
  }
  if(name)add(name,body.join('\n'));
  else add('个人介绍',source);
  return speakers;
}
// Reserve space for 600 escaped characters of rolling draft and the JSON envelope.
function importBatches(messages){
  const encoder=new TextEncoder(),batches=[];
  let batch=[],size=0;
  for(const text of messages){
    const chars=Array.from(text);
    for(let i=0;i<chars.length;i+=1800){
      const part=chars.slice(i,i+1800).join('');
      const bytes=encoder.encode(JSON.stringify(part)).length+1;
      if(size+bytes>12000||batch.length===400){batches.push(batch);batch=[];size=0}
      batch.push(part);size+=bytes;
    }
  }
  if(batch.length)batches.push(batch);
  return batches;
}
function setImportStatus(text, state=''){
  const status=el('memoryImportStatus');status.textContent=text;
  delete status.dataset.error;delete status.dataset.success;
  if(state)status.dataset[state]='true';
}
function renderMemoryEntry(m){
  const li=document.createElement('li');
  const wrap=document.createElement('div');wrap.className='mem-item';
  const cid=String(m.conv_id||'');
  if(cid.startsWith('fubuki_')||cid.startsWith('import_')){
    const tag=document.createElement('em');
    tag.className='mem-tag '+(cid.startsWith('fubuki_')?'is-fubuki':'is-user');
    tag.textContent=cid.startsWith('fubuki_')?'吹雪记忆':'关于我';
    wrap.append(tag);
  }
  const span=document.createElement('span');span.textContent=m.text||'';
  wrap.append(span);
  const del=document.createElement('button');del.type='button';del.className='hist-del';del.textContent='删除';
  del.onclick=()=>{
    historyPending.deletedMems.push(m.id);
    li.remove();
    if(!el('memoryList').children.length)el('memoryEmpty').hidden=false;
  };
  li.append(wrap,del);return li;
}
async function loadMemoryList(){
  const memList=el('memoryList'),memEmpty=el('memoryEmpty');
  memList.replaceChildren();memEmpty.hidden=true;
  try{
    const mRes=await fetch('/chat/memory');
    const mems=mRes.ok?(await mRes.json()).items||[]:[];
    if(!mems.length)memEmpty.hidden=false;
    for(const m of mems)memList.append(renderMemoryEntry(m));
  }catch{memEmpty.hidden=false}
}
let historyPending={deletedConvs:[],deletedMems:[]},historyCommitted=false;
let settingsSnapshot=null,settingsCommitted=false;
function syncDisplaySettingsUI(){
  const cur=window.avatarView?.getDisplaySettings?.();
  let fps=cur?.fps,aa=cur?.antialias;
  if(fps===undefined||aa===undefined){
    try{
      if(fps===undefined){
        const rawFps=localStorage.getItem('kondream.avatarFps');
        fps=rawFps!==null&&['0','30','50','60','120'].includes(rawFps)?Number(rawFps):60;
      }
      if(aa===undefined)aa=localStorage.getItem('kondream.avatarAA')!=='off';
    }catch{
      if(fps===undefined)fps=60;
      if(aa===undefined)aa=true;
    }
  }
  if(el('live2dFps'))el('live2dFps').value=String(fps);
  if(el('live2dAA'))el('live2dAA').value=aa?'on':'off';
}
function captureSettingsSnapshot(){
  settingsSnapshot={
    choice:el('choice').value,
    inference:el('inference').value,
    voiceSteps:el('voiceSteps').value,
    voiceVolume,
    uiVolume:window.uiSfx?.getVolume?.() ?? Number(el('uiVolume')?.value||55),
    live2dFps:el('live2dFps')?.value ?? '60',
    live2dAA:el('live2dAA')?.value ?? 'on',
  };
  settingsCommitted=false;
}
function restoreSettingsSnapshot(){
  if(!settingsSnapshot)return;
  const s=settingsSnapshot;
  el('choice').value=s.choice;
  el('inference').value=s.inference;
  voiceOptions.syncSteps?.(s.voiceSteps);
  el('voiceSteps').value=s.voiceSteps;
  el('key').value='';
  if(el('live2dFps'))el('live2dFps').value=s.live2dFps;
  if(el('live2dAA'))el('live2dAA').value=s.live2dAA;
  voiceVolume=s.voiceVolume;
  syncVolumeUI();
  if(playback?.gain)playback.gain.gain.value=voiceVolume;
  window.uiSfx?.setVolume?.(s.uiVolume,true);
  syncProviderUI();
}
async function openHistory(){
  const list=el('historyList'), empty=el('historyEmpty');
  historyPending={deletedConvs:[],deletedMems:[]};
  historyCommitted=false;
  list.replaceChildren();empty.hidden=true;
  resetMemoryImport();
  el('historyDialog').showModal();
  await loadMemoryList();
  try{
    const res=await fetch('/chat/history');
    const items=res.ok?(await res.json()).items||[]:[];
    if(!items.length){empty.hidden=false;return}
    for(const item of items){
      const li=document.createElement('li');
      const openBtn=document.createElement('button');
      openBtn.type='button';openBtn.className='hist-open'+(item.id===conversationId?' active':'');
      const title=document.createElement('strong');title.textContent=item.title;
      const meta=document.createElement('small');meta.textContent=`${formatTime(item.updated_at)} · ${item.count} 条消息`;
      openBtn.append(title,meta);
      openBtn.onclick=async()=>{
        if(busy)return;
        try{
          const detail=await fetch('/chat/history/'+item.id);
          if(detail.ok){
            renderConversation(await detail.json());
            el('historyDialog').close();
            playResumeLine();
          }
        }catch{}
      };
      const delBtn=document.createElement('button');
      delBtn.type='button';delBtn.className='hist-del';delBtn.textContent='删除';
      delBtn.onclick=()=>{
        historyPending.deletedConvs.push(item.id);
        li.remove();
        if(!list.children.length)empty.hidden=false;
      };
      li.append(openBtn,delBtn);list.append(li);
    }
  }catch{empty.hidden=false}
}
const sourceBox=el('importSource'),speaker=el('importSpeaker'),build=el('memoryImportBuild');
const localDraft=el('importLocal'),draftBox=el('importDraft'),preview=el('importPreview');
let speakers=new Map(),batches=[],operation=null,readVersion=0,sourceFormat='',importTarget='user';
const IMPORT_COPY={
  user:{
    desc:'粘贴个人介绍或聊天记录，也可以选择文件。群聊请用「昵称：发言」或 QQ 时间戳格式。',
    placeholder:'我喜欢……也可以直接粘贴聊天记录',
    aria:'个人介绍或聊天记录',
    personal:'全文都是我的个人介绍',
    speaker:'哪位是你？',
    choose:'请选择自己的昵称',
    chooseHint:'请选择自己的昵称，只会提炼所选发言。',
    wholeLabel:'按个人介绍处理，将使用全文。',
    review:'确认吹雪要记住的内容（可修改）',
    empty:'没有提炼出明确的个人信息，请换一段记录。',
    saved:'已保存到长期记忆，可在下方查看或删除。',
  },
  fubuki:{
    desc:'粘贴关于白上吹雪的设定、口头禅、经历、梗或相关聊天记录，也可选择文件。',
    placeholder:'例如：白上吹雪是 hololive 1期生和 GAMERS 成员，常自称白上或 FBKing……',
    aria:'关于白上吹雪的记忆资料',
    personal:'全文都是关于白上吹雪的资料',
    speaker:'选择相关发言人',
    choose:'请选择要提取的发言人',
    chooseHint:'请选择发言人，或勾选“全文都是关于白上吹雪的资料”。',
    wholeLabel:'按白上吹雪资料处理，将使用全文。',
    review:'确认要导入的白上吹雪记忆（可修改）',
    empty:'没有提炼出明确的吹雪记忆，请换一段资料。',
    saved:'已保存到白上吹雪记忆，后续聊天会自动参考。',
  },
};
function syncImportTargetUI(){
  const copy=IMPORT_COPY[importTarget];
  for(const btn of [el('importTargetUser'),el('importTargetFubuki')]){
    const on=btn.dataset.target===importTarget;
    btn.classList.toggle('active',on);
    btn.setAttribute('aria-selected',String(on));
  }
  el('importDesc').textContent=copy.desc;
  sourceBox.placeholder=copy.placeholder;
  sourceBox.setAttribute('aria-label',copy.aria);
  el('personalLabel').textContent=copy.personal;
  el('speakerLabel').textContent=copy.speaker;
  el('importReviewLabel').textContent=copy.review;
}
function setImportTarget(target){
  if(operation||importTarget===target)return;
  importTarget=target;
  syncImportTargetUI();
  if(target==='fubuki'&&sourceBox.value.trim())el('personalOnly').checked=true;
  readSource(sourceFormat);
}
for(const btn of [el('importTargetUser'),el('importTargetFubuki')]){
  btn.onclick=()=>setImportTarget(btn.dataset.target);
}
function lockImport(controller){
  operation=controller;
  for(const control of [sourceBox,speaker,el('personalOnly'),localDraft,el('memoryImportPick'),el('importSave'),draftBox,el('importTargetUser'),el('importTargetFubuki')])control.disabled=!!controller;
  build.disabled=!!controller||!batches.length;
  el('importStop').hidden=!controller;
}
function selectSpeaker(){
  const copy=IMPORT_COPY[importTarget];
  const messages=speakers.get(speaker.value)||[];
  batches=importBatches(messages);
  const text=messages.join('\n');
  preview.hidden=!text;preview.open=false;preview.querySelector('pre').textContent=text;
  localDraft.hidden=!text||Array.from(text).length>600;
  build.disabled=!text;
  el('importReview').hidden=true;draftBox.value='';
  if(!text){setImportStatus(speakers.size?copy.chooseHint:'支持 JSON、JSONL、TXT 和 Markdown，最大 5 MB。');return}
  const model=el('choice').selectedOptions[0].textContent;
  const label=el('speakerRow').hidden?copy.wholeLabel:'已选 '+messages.length+' 条。';
  setImportStatus(label+'共 '+Array.from(text).length+' 个字符。云端提炼会将所选内容和分批草稿发送给 '+model+'，预计 '+batches.length+' 次请求，可能产生费用。');
}
function readSource(format){
  const copy=IMPORT_COPY[importTarget];
  sourceFormat=format;
  speakers=new Map();speaker.replaceChildren();el('speakerRow').hidden=true;
  selectSpeaker();
  try{
    if(new Blob([sourceBox.value]).size>5*1024*1024)throw Error('内容不能超过 5 MB。');
    if(el('personalOnly').checked&&sourceBox.value.trim())speakers.set('个人介绍', [sourceBox.value.trim()]);
    else speakers=parseImport(sourceBox.value,format);
    if(!speakers.size){if(sourceBox.value.trim())throw Error('没有识别到有效发言。');return}
    speaker.add(new Option(copy.choose,''));
    for(const [name,items] of speakers)speaker.add(new Option(name+' · '+items.length+' 条',name));
    const names=[...speakers.keys()];
    el('speakerRow').hidden=names.length===1&&names[0]==='个人介绍';
    if(el('speakerRow').hidden)speaker.value=names[0];
    else if(importTarget==='user'&&names.every(n=>importedRole(n))&&names.filter(n=>importedRole(n)==='user').length===1)
      speaker.value=names.find(n=>importedRole(n)==='user');
    else if(importTarget==='fubuki'&&names.every(n=>importedRole(n))&&names.filter(n=>importedRole(n)==='pet').length===1)
      speaker.value=names.find(n=>importedRole(n)==='pet');
    selectSpeaker();
  }catch(e){setImportStatus(e.message,'error')}
}
function resetMemoryImport(){
  readVersion++;operation?.abort();lockImport(null);
  syncImportTargetUI();
  el('personalOnly').checked=false;sourceBox.value='';el('memoryImportFile').value='';el('memoryImportName').textContent='尚未选择文件';
  readSource();
}
function reviewDraft(text){
  draftBox.value=text;el('importReview').hidden=false;
  setImportStatus('请核对下方草稿，确认保存后才会写入记忆。');
  el('importReview').scrollIntoView({block:'nearest'});
}
async function buildImportedMemory(){
  if(operation||!batches.length)return;
  const copy=IMPORT_COPY[importTarget];
  const provider=currentProvider(),key=activeKeyInput().value.trim(),model=el('choice').value;
  if(!providerConfig[provider]&&!key){setImportStatus('请先在设置中配置当前模型的 API Key。','error');return}
  const header=provider==='gemini'?'X-Gemini-Key':'X-DeepSeek-Key';
  const controller=new AbortController();lockImport(controller);
  el('importReview').hidden=true;
  let draft='';
  try{
    for(const [index,messages] of batches.entries()){
      setImportStatus('正在提炼第 '+(index+1)+' / '+batches.length+' 批…');
      const result=await post('/chat/memory/import',{model,messages,draft,target:importTarget},key?{[header]:key}:{},controller.signal);
      if(controller.signal.aborted)return;
      if(typeof result.draft!=='string')throw Error('请重启本机聊天服务后重试。');
      draft=result.draft;
    }
    if(draft)reviewDraft(draft);
    else setImportStatus(copy.empty);
  }catch(e){if(operation===controller)setImportStatus(controller.signal.aborted?'已停止，未保存记忆。':e.message,'error')}
  finally{if(operation===controller)lockImport(null)}
}
el('importSave').onclick=async()=>{
  const copy=IMPORT_COPY[importTarget];
  const text=draftBox.value.trim();
  if(!text||Array.from(text).length>600){setImportStatus('请填写 1 至 600 字的记忆。','error');return}
  const controller=new AbortController();lockImport(controller);el('importStop').hidden=true;
  try{
    await post('/chat/memory/confirm',{text,target:importTarget});
    if(operation!==controller)return;
    resetMemoryImport();setImportStatus(copy.saved,'success');
    await loadMemoryList();
  }catch(e){if(operation===controller)setImportStatus(e.message,'error')}
  finally{if(operation===controller)lockImport(null)}
};
function currentProvider(){return el('choice').value.startsWith('gemini-')?'gemini':'deepseek'}
function activeKeyInput(){return el('key')}
// Clean up any legacy plaintext keys from browser localStorage.
try{localStorage.removeItem('pet_deepseek_key');localStorage.removeItem('pet_gemini_key')}catch{}
async function persistKey(p,remember){
  const input=el('key');
  const val=input.value.trim();
  if(remember){
    if(!val)return;
    const res=await post('/chat/key',{provider:p,key:val});
    if(res.saved){
      providerSaved[p]=true;
      providerConfig[p]=true;
      input.value='';
    }
  }else{
    await fetch('/chat/key/'+p,{method:'DELETE'});
    providerSaved[p]=false;
    providerConfig[p]=Boolean(providerEnv[p]);
  }
}
function syncProviderUI(){
  const provider=currentProvider(), gemini=provider==='gemini';
  el('keyLabel').textContent=gemini?'Gemini API Key':'DeepSeek API Key';
  const link=el('keyLink');
  link.href=gemini?'https://aistudio.google.com/apikey':'https://platform.deepseek.com/api_keys';
  link.textContent=gemini?'前往 Google AI Studio 获取密钥 ↗':'前往 DeepSeek 获取密钥 ↗';
  const hasEnv=Boolean(providerEnv[provider]);
  const saved=Boolean(providerSaved[provider]);
  const badge=el('keyBadge');
  badge.textContent=hasEnv?'环境变量':saved?'已加密保存':'未配置';
  badge.classList.toggle('ok',hasEnv||saved);
  el('key').placeholder=(hasEnv||saved)?'留空即用，粘贴新密钥可覆盖':'粘贴密钥，点完成自动加密保存';
  configured=Boolean(providerConfig[provider]);
}
function syncSendState(){
  const btn=el('send');
  btn.disabled=busy||modelWarming;
  btn.title=modelWarming?'语音模型预热中，请稍候…':'';
}
const GREETING_ZH='KONKON好狐～！我是白上吹雪！Hi Friends，今天过得怎么样？';
const GREETING_JA='コンコンキーツネ！白上フブキだよ！ハイフレンズ、今日はどんな一日だった？';
const WELCOME_BACK_LINES=[
  {zh:'欢迎回来～！白上一直在这里等你哦！',ja:'おかえりなさい！フブキはずっとここで待ってたよ！'},
  {zh:'KONKON！欢迎回来，今天辛苦啦！',ja:'コンコン！おかえりー！今日もおつかれさま！'},
  {zh:'哦？回来啦！快过来坐坐休息一下吧！',ja:'おっ、おかえり！こっちに来てゆっくり休んでね！'},
  {zh:'欢迎回来呀～接下来想和白上干什么呢？',ja:'おかえりなさい！次はフブキと何しようかな？'},
  {zh:'嘿嘿，终于等到你回来啦！',ja:'へへっ、やっと帰ってきたー！待ってたよ！'},
];
const NEW_CHAT_LINES=[
  {zh:'好耶，新回合开始！今天想聊什么呢？',ja:'よしっ、新しいトークだね！今日は何をおしゃべりする？'},
  {zh:'唔～这回要聊点什么好呢？随你挑话题！',ja:'うーん、次は何のお話をしようかな？なんでも聞いていいよ！'},
  {zh:'白上已经准备好啦！来说说今天想聊什么吧？',ja:'フブキは準備バッチリだよ！今日は何について話したい？'},
  {zh:'嘿嘿，换个新话题吧！你现在最想聊什么？',ja:'へへっ、新しい話題にしよう！今いちばん話したいことは何？'},
  {zh:'KONKON！要聊游戏、动画，还是随便吐槽一下？',ja:'コンコン！ゲームの話？アニメの話？それとも気楽な雑談にする？'},
  {zh:'耳朵竖起来啦～这次打算聊什么呢？',ja:'おみみピーンだよ！今回は何のお話しよっか？'},
];
const RESUME_CHAT_LINES=[
  {zh:'唔～让白上想想，上次我们聊到哪来着？',ja:'うーん、前回どこまでお話ししてたっけ？'},
  {zh:'翻翻狐狸笔记～上次的话题是这个吧！',ja:'キツネのメモ確認っと！前回はこんなお話だったね！'},
  {zh:'嘿嘿，接着上次继续聊吧～刚才说到哪了？',ja:'へへっ、前回の続きから話そうよ！どこまで話したっけ？'},
  {zh:'哦对对，我想起来了！我们继续吧～',ja:'あっ、そうそう思い出した！この続きから話そっか！'},
];
const OUTFIT_CHANGE_LINES=[
  {zh:'嘿嘿，换好啦！这身衣服好看吗？',ja:'へへっ、お着替え完了！この衣装、似合ってるかな？'},
  {zh:'锵锵～换上新造型啦！是不是超级帅气！',ja:'じゃーん！新しい衣装に着替えたよ！かっこいいでしょ？'},
  {zh:'换装完毕！狐狸尾巴也要配好才行～',ja:'着替え終わったよ！しっぽもバッチリ整えたからね！'},
  {zh:'怎么样怎么样？今天换个心情，这身不错吧！',ja:'どうどう？今日は気分転換だよ、いい感じでしょ！'},
  {zh:'好耶，换好衣服啦！快夸夸白上！',ja:'よしっ、着替えできたよ！ほめてほめて！'},
];
const TOUCH_LINES={
  // 呆毛：娇嗔惊讶、敏感炸毛型
  ahoge:[
    {zh:'呜哇！呆毛不可以乱拔啦，那可是本狐的雷达！',ja:'うわっ！アホ毛は引っ張っちゃダメだよ、大事なセンサーなんだから！',pose:'surprise'},
    {zh:'哎呀！戳到呆毛会弹起来的啦～',ja:'ひゃっ！アホ毛つついたらピョンって跳ねちゃうよ！',pose:'surprise'},
    {zh:'喂～拔掉的话吹雪可要变成普通白狐了哦！',ja:'もうっ、抜けたらただの白いキツネになっちゃうでしょ！',pose:'anger'},
    {zh:'呀啊！呆毛那里超级敏感的，轻一点嘛～',ja:'きゃっ！そこはすっごく敏感なんだから、やさしくしてよ！',pose:'shy'},
  ],
  // 耳朵：软萌怕痒、狐耳抖动型
  ears:[
    {zh:'唔嗯……耳朵痒痒的，狐耳都要抖起来啦～',ja:'んっ……おみみくすぐったいよ、ぴくぴくしちゃう！',pose:'shy'},
    {zh:'呼哇……耳尖好酥啊，再摸一下也不是不行哦～',ja:'ふわぁ……耳の先がぞわぞわするよ、もうちょっとだけならいいかも。',pose:'shy'},
    {zh:'嘿嘿，毛茸茸的吧？吹雪的狐狸耳朵可是超棒的！',ja:'えへへ、もふもふでしょ？フブキのキツネ耳は最高なんだから！',pose:'doya'},
    {zh:'哇啊，别吹气到耳朵里啦！犯规！',ja:'ひゃあっ、耳に息かけちゃダメだよ！ずるいっ！',pose:'surprise'},
  ],
  // 头部：温柔治愈、享受摸头型
  head:[
    {zh:'嘿嘿～被摸头好舒服呀，今天也辛苦你啦！',ja:'えへへ、なでなで気持ちいいなぁ。今日もお疲れさま！',pose:'smile'},
    {zh:'嗯～再多摸一会儿嘛，白上最喜欢这种感觉了。',ja:'うん、もっと撫でていいよ。こういうの、すごく好きだなぁ。',pose:'smile'},
    {zh:'呼呼，被你这样一摸，干劲一下子就满满的了！',ja:'ふふっ、そうやって撫でられると、元気がいっぱい湧いてくるよ！',pose:'joy'},
    {zh:'好耶～这是给乖孩子狐狸的奖励吗？',ja:'やったー！いい子にしてたごほうびかな？',pose:'joy'},
  ],
  // 嘴：俏皮嘟囔、爱闹咬人型
  mouth:[
    {zh:'唔唔……戳嘴巴的话，本狐可要咬下去咯！啊呜！',ja:'むぐっ……お口つついたら、ガブってしちゃうぞ！あむっ！',pose:'anger'},
    {zh:'唔～现在没在偷吃玉米啦！真的没有！',ja:'んもう、今はとうもろこしつまみ食いしてないよ！ほんとだって！',pose:'doya'},
    {zh:'嘟……突然点人家嘴唇，你是不是想听吹雪说话呀？',ja:'もうっ、急に口元に触るなんて、フブキとおしゃべりしたいの？',pose:'shy'},
    {zh:'唔啊、别捏脸颊旁边啦，说话会大舌头的～',ja:'ふぐぅ、お口のまわりつままないでよ、しゃべりにくくなっちゃう！',pose:'surprise'},
  ],
  // 手臂：元气互动、拉手邀约型
  arms:[
    {zh:'拉着袖子干嘛呀？想一起去打游戏吗？走起！',ja:'お袖ひっぱってどうしたの？一緒にゲームしよっか！いくぞー！',pose:'joy'},
    {zh:'哼哼，白上这双大袖子是不是超级飘逸？',ja:'ふふん、この大きなお袖、すっごくかっこいいでしょ？',pose:'doya'},
    {zh:'嘿咻～拉住手的话，可就不许中途松开咯！',ja:'よいしょっ、手をつないだら途中で離しちゃダメだよ！',pose:'smile'},
    {zh:'要击掌吗？来！耶——！',ja:'ハイタッチする？ほらっ、いぇーい！',pose:'joy'},
  ],
  // 身体：活泼撒娇、蹭蹭提醒型
  body:[
    {zh:'哇、突然戳过来干嘛啦，吓了本狐一跳！',ja:'わっ、急につつくんだもん、びっくりしたよ！',pose:'surprise'},
    {zh:'喂～一直在戳吹雪的衣服，是要帮我理褶皱吗？',ja:'もうっ、ずっと衣装つついて、シワ直してくれてるの？',pose:'question'},
    {zh:'嘿嘿，蹭过来啦？想撒娇的话直接说嘛～',ja:'えへへ、すりすりしてきた？甘えたいならちゃんと言ってよ。',pose:'smile'},
    {zh:'嗯哼，本狐随时待命！有什么想聊的就尽管说！',ja:'うんうん、いつでも準備オッケーだよ！何でも話しかけてね！',pose:'motivate'},
  ],
  // 胸部：害羞慌张、傲娇抗议型
  chest:[
    {zh:'呀啊——！你、你往哪里点呢！太犯规啦！',ja:'きゃあっ！ど、どこ触ってるの！反則だよっ！',pose:'shy'},
    {zh:'笨、笨蛋！就算隔着蝴蝶结也不可以乱戳啦！',ja:'ば、ばかっ！リボンの上でも勝手に触っちゃダメなんだから！',pose:'anger'},
    {zh:'呜……脸都烫起来了啦，真是的，坏心眼！',ja:'うぅ……顔が熱くなっちゃったじゃん。もう、いじわる！',pose:'shy'},
    {zh:'喂喂！再这样的话，白上可要真的生气咯！哼！',ja:'こらこらっ！もう一回やったら、本気で怒るんだからね！ぷんっ！',pose:'anger'},
  ],
  // 肚脐眼：怕痒炸裂、笑闹躲闪型
  navel:[
    {zh:'哇哈哈哈哈！肚子那里超级怕痒的啦！快停手！',ja:'あはははっ！お腹そこすっごくくすぐったいよ！やめてー！',pose:'joy'},
    {zh:'呀啊！冷冰冰的手指不要戳肚脐眼啦，要凉到了！',ja:'ひゃあっ！冷たい指でおへそつつかないでよ、冷えちゃうでしょ！',pose:'surprise'},
    {zh:'呜哇～再戳的话要笑出眼泪了啦！饶了我嘛！',ja:'うわぁん、笑いすぎて涙でちゃうよ！許してー！',pose:'shy'},
    {zh:'哼～虽然衣服设计得比较透气，但也不准偷袭肚子哦！',ja:'もうっ、ちょっと涼しいデザインだけど、お腹への不意打ちは禁止だよ！',pose:'anger'},
  ],
  // 下半身（腰部/裤裙）：慌张护裙、害羞跳脚型
  lower:[
    {zh:'哇啊！不要随便碰腰下面啦，本狐要跳起来咯！',ja:'わあっ！腰の下とか急にさわらないでよ、びっくりして飛び上がっちゃう！',pose:'surprise'},
    {zh:'喂～皮带和裤子好好的啦，不用你帮我检查！',ja:'こらっ、ベルトもズボンもちゃんとしてるから、確認しなくていいよ！',pose:'anger'},
    {zh:'呜……再往下点的话，吹雪可真的要拿玉米敲你了哦！',ja:'うぅ……これ以上下はダメなんだから、とうもろこしでポカッてするぞ！',pose:'shy'},
    {zh:'呀！你这只手在往哪儿摸呢～坏孩子狐狸可不理你了！',ja:'ひゃっ！手がどこいってるのさ、もう知らないんだからね！',pose:'shy'},
  ],
};
const lastPick={};
function pickLine(key,list){
  let idx=Math.floor(Math.random()*list.length);
  if(list.length>1&&idx===lastPick[key])idx=(idx+1)%list.length;
  lastPick[key]=idx;
  return list[idx];
}
function playTransientSpeech(key,list,{think=false,fade=true}={}){
  const line=pickLine(key,list);
  if(busy||modelWarming||!bootedUI){
    if(!fade)add(line.zh,false,line.ja);
    return;
  }
  const waiting=makeWaiting();
  const p=prepare();
  if(think)window.avatarView?.think();
  let row=null;
  const show=()=>{
    if(!row){
      row=add(line.zh,false,line.ja);
      if(fade)p.onDone=scheduleWelcomeFade(row);
    }
  };
  p.waiting=waiting;
  p.onStart=show;
  p.onFail=show;
  p.onAutoplayBlocked=()=>{show();queueAutoplayRetry(line,fade?row:null)};
  if(line.pose)p.pose=line.pose;
  speak(line.ja,p,line.zh);
}
window.addEventListener('outfit-changed',()=>playTransientSpeech('outfit',OUTFIT_CHANGE_LINES,{think:false,fade:true}));
window.addEventListener('avatar-touched',e=>{
  const part=e.detail?.part;
  const lines=TOUCH_LINES[part];
  if(lines&&!busy&&!playback)playTransientSpeech('touch:'+part,lines,{think:false,fade:true});
});
function playResumeLine(){
  playTransientSpeech('resume',RESUME_CHAT_LINES,{think:true,fade:true});
}
let autoGreeted=false, bootedUI=false, bootRestored=false, voiceReady=false, activeEngine=null, pollTimer=null, bootRevealTimer=null;
const MIN_BOOT_MS=5000;
const mainCard=document.querySelector('main');
function scheduleWelcomeFade(row){
  return ()=>setTimeout(()=>{
    row.classList.add('fade-out');
    setTimeout(()=>row.remove(),320);
  },1000);
}
function queueAutoplayRetry(line,row){
  const retry=()=>{
    document.removeEventListener('pointerdown',retry,true);
    document.removeEventListener('keydown',retry,true);
    if(busy||playback||(row&&!row.isConnected))return;
    const p=prepare();
    if(row)p.onDone=scheduleWelcomeFade(row);
    speak(line.ja,p,line.zh);
  };
  document.addEventListener('pointerdown',retry,true);
  document.addEventListener('keydown',retry,true);
}
function tryAutoGreet(){
  if(autoGreeted||!bootedUI||busy||playback)return;
  autoGreeted=true;
  if(bootRestored){
    const line=WELCOME_BACK_LINES[Math.floor(Math.random()*WELCOME_BACK_LINES.length)];
    const row=add(line.zh,false,line.ja);
    const p=prepare();
    p.onDone=scheduleWelcomeFade(row);
    p.onAutoplayBlocked=()=>queueAutoplayRetry(line,row);
    speak(line.ja,p,line.zh);
  }else{
    const line={zh:GREETING_ZH,ja:GREETING_JA};
    const p=prepare();
    p.onAutoplayBlocked=()=>queueAutoplayRetry(line,null);
    speak(line.ja,p,line.zh);
  }
}
async function revealUI(ready){
  if(bootedUI)return;
  bootedUI=true;
  clearTimeout(bootRevealTimer);
  bootRevealTimer=null;
  bootRestored=await loadLatestHistory();
  mainCard?.classList.remove('booting');
  if(!bootRestored&&!el('log').children.length)add(GREETING_ZH,false,GREETING_JA);
  if(ready)tryAutoGreet();
}
bootRevealTimer=setTimeout(()=>revealUI(voiceReady),MIN_BOOT_MS);
async function pollVoiceStatus(){
  clearTimeout(pollTimer);
  let delay=4000;
  try{
    const res=await fetch('/health');
    if(res.ok){
      const data=await res.json();
      if(data.engine)activeEngine=data.engine;
      voiceReady=data.status==='ready';
      const warming=data.status==='loading'||data.status==='warming'||data.status==='releasing';
      if(warming)delay=1000;
      if(warming!==modelWarming){
        modelWarming=warming;
        syncSendState();
      }
      if(bootedUI&&data.status==='ready')tryAutoGreet();
    }
  }catch{}
  pollTimer=setTimeout(pollVoiceStatus,delay);
}
const volumeKey='pet_voice_volume';
let voiceVolume=1;
try{
  const savedVol=Number(localStorage.getItem(volumeKey) ?? 1);
  if(Number.isFinite(savedVol)&&savedVol>=0&&savedVol<=1.5)voiceVolume=savedVol;
}catch{}
function syncVolumeUI(){
  const pct=Math.round(voiceVolume*100);
  el('volume').value=String(pct);
  el('volumeVal').textContent=pct+'%';
  el('volume').style.setProperty('--level',pct/150*100+'%');
}
const voiceOptions=configureVoiceSteps(el('voiceSteps'));
function makeWaiting(){
  const row=document.createElement('article'), bubble=document.createElement('div');
  row.className='pet';
  bubble.setAttribute('aria-label','正在运行');
  const dots=document.createElement('span');
  dots.className='typing';dots.setAttribute('aria-hidden','true');dots.innerHTML='<i></i><i></i><i></i>';
  bubble.append(dots);
  row.append(bubble);el('log').append(row);el('log').scrollTop=el('log').scrollHeight;return row;
}
function notice(text,isError=false){
  const n=el('notice');
  n.textContent=text;
  n.classList.toggle('error',Boolean(isError&&text));
  n.title=isError&&text?'点击关闭提示':'';
}
async function post(url,data,headers={},signal){
  const res=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json',...headers},body:JSON.stringify(data),signal});
  if((res.status===404||res.status===405)&&url.startsWith('/chat/memory/')){
    throw Error('当前本机服务不支持此操作。请重启桌宠服务，保留本页后重试。');
  }
  const result=await res.json();
  if(!res.ok) throw Error(typeof result.detail==='string'?result.detail:'请求失败，请检查设置或缩短消息。');
  return result;
}
function clearBubbleState(p){
  const b=p?.bubble;
  if(!b)return;
  b.classList.remove('is-playing','is-paused','is-loading');
  b.setAttribute('aria-pressed','false');
  b.title='点击播放日语语音';
}
function add(text,user=false,read=false){
  const row=document.createElement('article'), bubble=document.createElement('div');
  row.className=user?'user':'pet'; bubble.textContent=text; row.append(bubble);
  if(read){
    bubble.classList.add('speakable');
    bubble.setAttribute('role','button');
    bubble.setAttribute('aria-pressed','false');
    bubble.tabIndex=0;
    bubble.title='点击播放日语语音';
    bubble.setAttribute('aria-label',text+'（点击播放或停止日语语音）');
    const toggle=()=>{
      if(busy||modelWarming)return;
      window.uiSfx?.play('tap');
      if(playback && playback.bubble===bubble){
        stop(false,true);
        return;
      }
      const p=prepare();
      p.bubble=bubble;
      bubble.classList.add('is-loading');
      bubble.setAttribute('aria-pressed','true');
      bubble.title='点击取消语音准备';
      speak(read,p,text);
    };
    bubble.onclick=()=>{if(!window.getSelection()?.toString())toggle()};
    bubble.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();toggle()}};
  }
  el('log').append(row);el('log').scrollTop=el('log').scrollHeight;return row;
}
function stop(soft=false,smoothReset=false){
  const p=playback;if(!p)return;
  playback=null;p.cancel.abort();p.waiting?.remove();p.waiting=null;
  clearBubbleState(p);
  window.avatarView?.reset(soft===true||smoothReset===true?2000:0);
  window.bgmPlayer?.duck(false);
  p.ctx?.close().catch(()=>{});
  if(p.id)fetch('/v1/turns/'+p.id,{method:'DELETE'}).catch(()=>{});
  notice('');
  if(soft===true&&p.onDone)p.onDone();
}
function prepare(){
  stop();
  const p=playback={cancel:new AbortController()};
  // Resume during the send gesture, before waiting for the cloud reply.
  try{
    p.ctx=new AudioContext();
    p.ready=p.ctx.resume().then(()=>true,()=>false);
    p.engine=voiceOptions.engine.value;
    p.wake=post('/v1/wake?engine='+p.engine,{},{},p.cancel.signal).catch(e=>({error:e.message}));
  }catch{p.ready=Promise.resolve(false)}
  return p;
}
async function* audioEvents(response){
  const reader=response.body.pipeThrough(new TextDecoderStream()).getReader();
  let tail='';
  try{
    while(true){
      const {done,value}=await reader.read();
      if(done)break;
      const rows=(tail+value).split('\n');
      tail=rows.pop();
      for(const row of rows)if(row.trim())yield JSON.parse(row);
    }
    if(tail.trim())yield JSON.parse(tail);
  }finally{reader.releaseLock()}
}
async function speak(text,p,reply){
  const signal=p.cancel.signal;
  if(playback!==p)return;
  try{
    notice('正在准备日语语音，首次加载模型可能需要几分钟…');
    const wake=await p.wake;
    if(!wake||wake.error)throw Error(wake?.error||'语音服务不可用。');
    const steps=Number(el('voiceSteps').value);
    for(let n=0;;n++){
      const h=await (await fetch('/health',{signal})).json();
      if(h.status==='ready'){
        break;
      }
      if(h.status==='error'||n>1200)throw Error('语音引擎未就绪，请检查语音台。');
      await new Promise(r=>setTimeout(r,150));
    }
    notice('正在生成语音…');
    const turn=await post('/v1/turns',{text:text.replace(/[<>\[\]*#`]/g,''),steps,engine:p.engine},{},signal);
    p.id=turn.id;
    const res=await fetch(turn.stream,{signal});
    if(!res.ok)throw Error('本轮已结束。');
    const buffers=[];
    let count;
    for await(const event of audioEvents(res)){
      if(event.type==='error')throw Error(event.message);
      if(event.type==='done')count=event.count;
      if(event.type!=='audio')continue;
      signal.throwIfAborted();
      const bytes=Uint8Array.fromBase64 ? Uint8Array.fromBase64(event.wav_base64)
        : Uint8Array.from(atob(event.wav_base64),c=>c.charCodeAt(0));
      buffers.push({audio:await p.ctx.decodeAudioData(bytes.buffer),mouth:event.mouth,hz:event.mouth_hz});
    }
    if(!buffers.length||buffers.length!==count)throw Error('语音生成未完成。');
    if(!await Promise.race([p.ready,new Promise(r=>setTimeout(()=>r(false),1500))]) ||
        p.ctx.state!=='running'){
      if(p.onAutoplayBlocked){const cb=p.onAutoplayBlocked;stop();cb();return;}
      throw Error('浏览器未允许自动播放。');
    }
    if(playback!==p)return;
    let next=p.ctx.currentTime+.02;
    const gain=p.ctx.createGain();
    gain.gain.value=voiceVolume;
    gain.connect(p.ctx.destination);
    p.gain=gain;
    const clips=[];
    for(const buf of buffers){
      const source=p.ctx.createBufferSource();
      source.buffer=buf.audio;source.connect(gain);
      if(buf===buffers.at(-1))source.onended=()=>{if(playback===p)stop(true)};
      clips.push({start:next,end:next+buf.audio.duration,mouth:buf.mouth,hz:buf.hz});
      source.start(next);next+=buf.audio.duration;
    }
    p.waiting?.remove();p.waiting=null;
    p.started=true;
    window.bgmPlayer?.duck(true);
    if(p.bubble){
      p.bubble.classList.remove('is-loading','is-paused');
      p.bubble.classList.add('is-playing');
      p.bubble.setAttribute('aria-pressed','true');
      p.bubble.title='点击停止日语语音';
    }
    p.onStart?.();
    window.avatarView?.react(reply,{ctx:p.ctx,clips},p.pose||null);
    notice('');
  }catch(e){
    if(playback===p){const failCb=p.onFail;stop();failCb?.();notice(e.message+' 可点击气泡重试。',true)}
  }
}
function reset(isNewChat=false){
  stop();window.avatarView?.reset();
  conversationId=newConversationId();transcript=[];historyText=[];
  el('log').replaceChildren();el('message').value='';
  if(bootedUI){
    if(isNewChat)playTransientSpeech('newChat',NEW_CHAT_LINES,{think:true,fade:false});
    else add(GREETING_ZH,false,GREETING_JA);
  }
  notice('');
}
async function send(){
  const input=el('message'),text=input.value.trim(),provider=currentProvider(),key=activeKeyInput().value.trim();
  if(!text||busy||modelWarming)return;
  if(!providerConfig[provider]&&!key){syncProviderUI();syncDisplaySettingsUI();captureSettingsSnapshot();dialog.showModal();return}
  if(key&&!/^[!-~]+$/.test(key)){notice('密钥格式不正确。',true);return}
  window.uiSfx?.play('tap_big');
  stop();busy=true;input.readOnly=true;notice('');
  for(const id of ['send','historyBtn','clear','settings'])el(id).disabled=true;
  window.avatarView?.think();
  const voice=prepare();
  const sent=add(text,true);input.value='';const waiting=makeWaiting();
  try{
    let messages=[...historyText.slice(-6),text];
    while(messages.length>1&&new TextEncoder().encode(JSON.stringify(messages)).length>4000)messages.splice(0,2);
    const keyHeader=provider==='gemini'?'X-Gemini-Key':'X-DeepSeek-Key';
    const {reply,speech}=await post('/chat/send',{messages,language:'zh_ja',model:el('choice').value},
      key?{[keyHeader]:key}:{});
    historyText=[...messages,reply].slice(-6);
    transcript.push({role:'user',text},{role:'pet',text:reply,...(speech?{speech}:{})});
    saveTranscript(keyHeader,key);
    if(voice && playback===voice){
      if(speech){voice.waiting=waiting;await speak(speech,voice,reply);}
      else {stop();notice('未收到有效日语台词，本轮仅显示中文。')}
    }
    waiting.remove();
    const row=add(reply,false,speech);
    const bubble=row.firstElementChild;
    if(voice && playback===voice && voice.started && bubble?.classList.contains('speakable')){
      voice.bubble=bubble;
      bubble.classList.add('is-playing');
      bubble.setAttribute('aria-pressed','true');
      bubble.title='点击停止日语语音';
    }
    if(!playback)window.avatarView?.react(reply);
  }catch(e){
    stop();window.avatarView?.reset();sent.remove();waiting.remove();input.value=text;notice('发送失败：'+e.message,true);
  }finally{
    busy=false;input.readOnly=false;for(const id of ['historyBtn','clear','settings'])el(id).disabled=false;syncSendState();
    input.focus();
  }
}
syncVolumeUI();
el('volume').oninput=()=>{
  voiceVolume=Number(el('volume').value)/100;
  syncVolumeUI();
  if(playback?.gain)playback.gain.gain.value=voiceVolume;
};
function bindVolumeWheel(container,slider){
  if(!container||!slider)return;
  container.addEventListener('wheel',e=>{
    if(e.ctrlKey||slider.disabled||!e.deltaY)return;
    e.preventDefault();
    const step=Number(slider.step)||5;
    const min=Number(slider.min)||0;
    const max=Number(slider.max)||100;
    const cur=Number(slider.value);
    const dir=e.deltaY<0?1:-1;
    const next=Math.max(min,Math.min(max,Math.round((cur+dir*step)/step)*step));
    if(next!==cur){
      slider.value=String(next);
      slider.dispatchEvent(new Event('input',{bubbles:true}));
    }
  },{passive:false});
}
for(const row of document.querySelectorAll('.volume-row')){
  bindVolumeWheel(row,row.querySelector('input[type="range"]'));
}
bindVolumeWheel(el('bgmVolPop'),el('miniBgmVolume'));
let saveToastHideTimer=null,saveToastOutTimer=null;
function showSaveToast(text='保存成功'){
  const toast=el('saveToast');
  if(!toast)return;
  clearTimeout(saveToastHideTimer);
  clearTimeout(saveToastOutTimer);
  toast.textContent=text;
  toast.hidden=false;
  toast.classList.remove('is-visible');
  void toast.offsetWidth;
  toast.classList.add('is-visible');
  saveToastHideTimer=setTimeout(()=>{
    toast.classList.remove('is-visible');
    saveToastOutTimer=setTimeout(()=>{toast.hidden=true;},260);
  },1800);
}
window.showSaveToast=showSaveToast;
el('historyBtn').onclick=openHistory;
el('historyClose').onclick=async()=>{
  const saveBtn=el('historyClose');
  saveBtn.disabled=true;
  try{
    const convs=[...historyPending.deletedConvs];
    const mems=[...historyPending.deletedMems];
    historyPending={deletedConvs:[],deletedMems:[]};
    for(const cid of convs){
      try{
        await fetch('/chat/history/'+cid,{method:'DELETE'});
        if(cid===conversationId)reset();
      }catch{}
    }
    for(const mid of mems){
      try{await fetch('/chat/memory/'+mid,{method:'DELETE'});}catch{}
    }
    historyCommitted=true;
    el('historyDialog').close();
    showSaveToast('保存成功');
  }finally{saveBtn.disabled=false;}
};
el('historyDialog').addEventListener('close',()=>{
  if(!historyCommitted)historyPending={deletedConvs:[],deletedMems:[]};
  historyCommitted=false;
  resetMemoryImport();
});
el('memoryImportPick').onclick=()=>el('memoryImportFile').click();
el('memoryImportFile').onchange=async e=>{
  const file=e.target.files[0];if(!file)return;
  resetMemoryImport();const version=readVersion;
  el('memoryImportName').textContent=file.name;
  try{
    if(file.size>5*1024*1024)throw Error('文件不能超过 5 MB。');
    const text=await file.text();if(version!==readVersion)return;
    sourceBox.value=text;readSource(file.name.split('.').pop().toLowerCase());
  }catch(error){if(version===readVersion)setImportStatus(error.message,'error')}
};
sourceBox.oninput=()=>{readVersion++;el('memoryImportName').textContent='手动输入';readSource()};
el('personalOnly').onchange=()=>readSource(sourceFormat);
speaker.onchange=selectSpeaker;
localDraft.onclick=()=>reviewDraft(preview.querySelector('pre').textContent);
el('importStop').onclick=()=>operation?.abort();
build.onclick=buildImportedMemory;
el('choice').onchange=()=>{el('key').value='';syncProviderUI()};
el('settings').onclick=()=>{
  syncProviderUI();
  syncDisplaySettingsUI();
  const st=el('tuiStatus');
  if(st){st.textContent='';st.classList.remove('is-err');}
  el('memory').textContent='释放后下次朗读会重新加载，聊天记录保留。';
  captureSettingsSnapshot();
  dialog.showModal();
};
dialog.addEventListener('close',()=>{
  if(!settingsCommitted)restoreSettingsSnapshot();
  settingsCommitted=false;
  settingsSnapshot=null;
});
el('release').onclick=async()=>{
  el('release').disabled=true;
  el('memory').textContent='正在释放…';
  try{
    await post('/v1/release',{});
    el('memory').textContent='模型已释放。下次朗读会重新加载。';
  }catch(e){el('memory').textContent=e.message}
  finally{el('release').disabled=false}
};
el('forget').onclick=async()=>{
  const provider=currentProvider(), input=el('key');
  input.value='';
  try{await persistKey(provider,false);}catch{}
  syncProviderUI();
  input.focus();
};
dialog.querySelector('form').onsubmit=async e=>{
  e.preventDefault();
  const provider=currentProvider();
  if(el('key').value.trim()){
    try{await persistKey(provider,true);}catch(err){notice(err.message,true);return;}
  }
  syncProviderUI();
  try{localStorage.setItem(volumeKey,String(voiceVolume))}catch{}
  if(el('uiVolume'))window.uiSfx?.setVolume?.(Number(el('uiVolume').value),true);
  if(el('live2dFps')||el('live2dAA')){
    window.avatarView?.applyDisplaySettings?.({
      fps:Number(el('live2dFps')?.value ?? 60),
      antialias:(el('live2dAA')?.value ?? 'on')!=='off',
    });
  }
  settingsCommitted=true;
  dialog.dataset.sound='tap_big';dialog.close();notice('');showSaveToast('保存成功');el('message').focus();
  const nextEngine=voiceOptions.engine.value;
  if(activeEngine&&nextEngine!==activeEngine){
    stop();
    activeEngine=nextEngine;
    voiceReady=false;
    modelWarming=true;
    syncSendState();
    post('/v1/wake?engine='+nextEngine,{})
      .then(()=>pollVoiceStatus())
      .catch(err=>{modelWarming=false;syncSendState();notice('切换引擎失败：'+err.message,true);});
  }
};
el('message').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send()}};
const keychain=document.querySelector('.binder-keychain');
if(keychain){
  const jiggle=()=>{keychain.classList.remove('is-jiggling');void keychain.offsetWidth;keychain.classList.add('is-jiggling');window.uiSfx?.play('binder')};
  keychain.onclick=jiggle;
  keychain.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();jiggle()}};
  keychain.onanimationend=e=>{if(e.animationName==='strap-jiggle')keychain.classList.remove('is-jiggling')};
}
el('send').onclick=send;el('clear').onclick=()=>reset(true);el('notice').onclick=()=>notice('');
el('openTui')?.addEventListener('click',async()=>{
  const btn=el('openTui'),st=el('tuiStatus');
  if(!btn||btn.disabled)return;
  btn.disabled=true;
  if(st){st.textContent='正在打开…';st.classList.remove('is-err');}
  try{
    await post('/v1/open-tui',{});
    if(st){st.textContent='已打开监控 TUI';st.classList.remove('is-err');}
  }catch(err){
    if(st){st.textContent='打开失败：'+err.message;st.classList.add('is-err');}
    notice('打开 TUI 失败：'+err.message,true);
  }finally{
    setTimeout(()=>{btn.disabled=false;},1200);
  }
});
window.addEventListener('pagehide',()=>{stop();el('key').value=''});
reset();
fetch('/chat/config').then(r=>r.json()).then(data=>{
  providerEnv=data.env||{deepseek:Boolean(data.configured),gemini:false};
  providerSaved=data.saved||{deepseek:false,gemini:false};
  providerConfig=data.providers||{deepseek:Boolean(data.configured),gemini:false};
  syncProviderUI();
  if(!providerConfig[currentProvider()])notice('首次使用请在设置中填写 API Key。');
}).catch(()=>notice('本机聊天服务未连接。'));
pollVoiceStatus();
