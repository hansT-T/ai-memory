'use strict';
const state={q:''};
const promptBox=$('prompt'),vendor=$('vendor'),model=$('model'),project=$('project'),flow=$('flow');
const ask=a=>api(a.op==='send'&&a.files?.length?'chat/send':'chat',a);
function webResult(t){
  const row=draw('div','web-result');
  if(t.web.searched)row.append(draw('span','','模型已发起搜索'));
  for(const page of t.web.pages||[]){
    try{
      const u=new URL(page.url);
      if(!['http:','https:'].includes(u.protocol)||u.username||u.password)continue;
      const engine=u.hostname==='lite.duckduckgo.com'?'DuckDuckGo':u.hostname==='www.bing.com'?'Bing':'';
      const label=(page.ok?'已读取 · ':'读取失败 · ')+(engine?engine+' 搜索':u.hostname);
      const a=link(u.href,label);
      a.title=u.href;a.target='_blank';a.rel='noopener noreferrer';row.append(a);
    }catch{}
  }
  return row;
}
const effort=$('effort'),strength=new Map();
const tierKey=()=>vendor.value+'/'+model.value;
// Keep the original selects as the single source of truth across rotations.
const phone=matchMedia('(max-width:600px), (max-height:500px) and (pointer:coarse) and (max-width:960px)');
const sheet=$('phone-sheet');
const slots={
  'phone-project':['project'],'phone-actions':['fork-box','indexed','rename','remove'],
  'phone-refresh':['refresh'],'phone-quota':['quota-open']
};
const homes=new Map();
const desktopPlaceholder=promptBox.placeholder;
const intro=$('phone-intro');
try{intro.hidden=localStorage.getItem('ai-memory.mobile-notice')==='1';}catch{intro.hidden=false;}
function hideIntro(){
  if(intro.hidden)return;
  intro.hidden=true;
  try{localStorage.setItem('ai-memory.mobile-notice','1');}catch{}
}
intro.querySelector('button').onclick=hideIntro;
function placeTools(){
  if(sheet.open)sheet.close();
  document.body.classList.remove('open');
  document.body.classList.toggle('phone',phone.matches);
  promptBox.placeholder=phone.matches?'输入消息…':desktopPlaceholder;
  for(const [target,ids] of Object.entries(slots)){
    for(const id of ids){
      const el=$(id);
      if(phone.matches){
        const home=document.createComment(id);
        homes.set(id,home);el.before(home);$(target).append(el);
      }else if(homes.has(id)){
        homes.get(id).replaceWith(el);homes.delete(id);
      }
    }
  }
  phoneSummary();resize();fitViewport();
}
function phoneSummary(){
  if(!phone.matches)return;
  $('phone-title').textContent=$('title').textContent;
  $('phone-model').textContent=names[vendor.value]+' · '+(model.selectedOptions[0]?.text||'选择模型');
  $('phone-effort').textContent=model.value?'· '+(effort.value||'默认'):'';
  if(sheet.open&&!$('phone-choices').hidden)phoneChoices();
}
function bindChoices(target,select,cls){
  const rows=[...select.options].map(opt=>{
    const b=button(opt.text,()=>{
      if(select.value===opt.value)return;
      select.value=opt.value;
      select.dispatchEvent(new Event('change'));
    },cls,select===vendor?opt.value:'');
    b.disabled=select.disabled||opt.disabled;
    b.setAttribute('aria-pressed',String(opt.selected));
    return b;
  });
  $(target).replaceChildren(...rows);
}
function phoneChoices(){
  bindChoices('phone-vendors',vendor,'client-option');
  bindChoices('phone-models',model,'model-option');
  bindChoices('phone-levels',effort,'level-option');
  const list=$('phone-models'),current=list.querySelector('[aria-pressed=true]');
  if(current)list.scrollTop=current.offsetTop-(list.clientHeight-current.offsetHeight)/2;
}
function showSheet(options=false){
  $('phone-heading').textContent=options?'对话选项':'模型与思考强度';
  $('phone-choices').hidden=options;$('phone-options').hidden=!options;
  sheet.showModal();
  if(!options)phoneChoices();
  sheet.scrollTop=0;
}
$('phone-pick').onclick=()=>showSheet();
$('phone-more').onclick=()=>showSheet(true);
$('phone-done').onclick=()=>sheet.close();
sheet.onclick=e=>{
  if(e.target===sheet&&e.clientY<sheet.getBoundingClientRect().top)sheet.close();
};
// iOS can resize only the visual viewport when the keyboard opens.
function fitViewport(){
  const viewport=window.visualViewport,studio=document.querySelector('.studio');
  if(!phone.matches||!viewport||viewport.scale!==1||innerHeight-viewport.height<90){
    studio.style.removeProperty('height');studio.style.removeProperty('top');return;
  }
  studio.style.height=viewport.height+'px';
  studio.style.top=viewport.offsetTop+'px';
}
window.visualViewport?.addEventListener('resize',fitViewport);
window.visualViewport?.addEventListener('scroll',fitViewport);
phone.addEventListener('change',placeTools);
placeTools();

function chooseEffort(preferred){
  const levels=ui.catalog[vendor.value]?.efforts?.[model.value]||[];
  const options=levels.map(level=>new Option(level,level));
  const gemini=vendor.value==='antigravity';
  if(!gemini||!levels.length)options.unshift(new Option('模型默认',''));
  effort.replaceChildren(...options);
  const fallback=gemini?model.value.split('-').at(-1):'ultra';
  const value=preferred??strength.get(tierKey())??fallback;
  effort.value=levels.includes(value)?value:options[0].value;
  effort.title=levels.length?'思考强度 · '+effort.selectedOptions[0].text:'该模型没有公布可选思考强度';
}
function selectModels(entry){
  const groups=new Map(),src=vendor.value;
  for(const [key,name] of Object.entries(entry?.models||{})){
    const grouped=src==='antigravity'&&entry.efforts?.[key]?.length;
    const id=grouped?key.slice(0,key.lastIndexOf('-')):key;
    if(!groups.has(id)||ui.selected[src]===key){
      groups.set(id,new Option(grouped?name.replace(/\s*\([^()]+\)$/,''):name,key));
    }
  }
  return [...groups.values()];
}
const running=t=>t&&['queued','running'].includes(t.status);
const label={auto_fork:'原会话占用 · 已自动分支',auto_copy:'分支不可用 · 已用上下文副本',start:'上下文副本',fork:'原生分支',resume:'原生续聊',copy:'分支记录'};
const ui={catalog:{},chat:null,stream:null,active:null,submitting:false,selected:{},epoch:0,query:0};
const link=(target,text)=>{const a=draw('a','',text);a.href=target;return a;};
const guard=fn=>async(...args)=>{try{await fn(...args);}catch(e){toast(e.message);}};
const control=(id,fn)=>$(id).onclick=guard(fn);
// Files stay in the browser until Send. History loads only names and sizes.
let draftFiles=[];
const maxBytes=8*1024*1024;
const fileSize=n=>n<1024?n+' B':n<1048576?Math.ceil(n/1024)+' KB':(n/1048576).toFixed(1)+' MB';
function fileCard(file){
  const chip=draw('div','file-card');
  const info=draw('div','file-info');
  info.append(draw('strong','',file.name),draw('small','',fileSize(file.size)));
  chip.title=file.name;chip.append(icon('clip'),info);
  return chip;
}
function setFiles(files){
  if(files.length>5||files.reduce((n,f)=>n+f.size,0)>maxBytes)throw Error('每条消息最多 5 个附件，合计不超过 8 MiB');
  if(files.some(f=>!f.size))throw Error('不能上传空文件');
  if(files.some(f=>f.name.length>180))throw Error('文件名过长，请先重命名');
  draftFiles=files;
  const list=$('file-list');
  for(const img of list.querySelectorAll('img'))URL.revokeObjectURL(img.src);
  list.replaceChildren();
  $('file-draft').hidden=!files.length;
  promptBox.placeholder=files.length?'输入关于附件的问题…':phone.matches?'输入消息…':desktopPlaceholder;
  files.forEach((file,i)=>{
    const chip=fileCard(file);
    if(/\.(png|jpe?g|webp)$/i.test(file.name)){
      const img=draw('img');img.alt='';img.src=URL.createObjectURL(file);
      img.onerror=()=>img.replaceWith(icon('clip'));
      chip.firstChild.replaceWith(img);
    }
    chip.append(button('移除 '+file.name,()=>{if(!ui.submitting)setFiles(files.filter((_,j)=>i!==j));},'icon-button','close'));
    list.append(chip);
  });
}
function addFiles(files){
  if(ui.submitting||ui.chat?.blocked)return;
  try{setFiles([...draftFiles,...files]);}catch(e){toast(e.message);}
}
function encodeFile(file){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve({name:file.name,data:reader.result.split(',')[1]});
    reader.onerror=()=>reject(Error('无法读取附件，请重新选择'));
    reader.readAsDataURL(file);
  });
}
async function loadFile(chat,file){
  const res=await fetch('/api/chat/file',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-With':'local-memory'},
    body:JSON.stringify({chat,id:file.id})});
  if(!res.ok)throw Error('无法获取附件，可能已被删除');
  const blob=await res.blob();
  return new File([blob],file.name,{type:'application/octet-stream'});
}
function pastFiles(turn){
  const list=draw('div','past-files'),chat=ui.chat.id;
  for(const file of turn.files){
    const chip=fileCard(file);
    chip.append(button('下载 '+file.name,guard(async()=>{
      const url=URL.createObjectURL(await loadFile(chat,file));
      const a=link(url,'下载');a.download=file.name;document.body.append(a);a.click();a.remove();
      setTimeout(()=>URL.revokeObjectURL(url),60000);
    }),'icon-button','download'),button('再次附上 '+file.name,guard(async()=>{
      const f=await loadFile(chat,file);
      if(ui.chat?.id===chat)addFiles([f]);
    }),'icon-button','plus'));
    list.append(chip);
  }
  return list;
}
async function replayFiles(turn){
  if(draftFiles.length&&!await dialog('替换待发送附件？',[draw('p','','将使用原消息中的附件。')],'替换'))return;
  const id=ui.chat.id,files=await Promise.all((turn.files||[]).map(f=>loadFile(id,f)));
  if(ui.chat?.id===id&&!ui.active&&!ui.submitting)return files;
}
$('attach').onclick=()=>$('file-input').click();
$('file-input').onchange=e=>{addFiles(e.target.files);e.target.value='';};
promptBox.addEventListener('paste',e=>{
  if(e.clipboardData?.files.length){e.preventDefault();addFiles(e.clipboardData.files);}
});
for(const name of ['dragover','drop','dragleave']){
  document.addEventListener(name,e=>{
    if(!e.dataTransfer?.types.includes('Files'))return;
    e.preventDefault();
    $('dock').classList.toggle('dragging',name==='dragover');
    if(name==='drop')addFiles(e.dataTransfer.files);
  });
}

function dialog(title,content,label='确认'){
  const d=$('popup');
  $('dialog-title').textContent=title;
  $('fields').replaceChildren(...content);
  $('accept').hidden=!label;$('accept').textContent=label;
  d.returnValue='cancel';d.showModal();
  return new Promise(resolve=>{d.onclose=()=>resolve(d.returnValue==='ok');});
}
function resize(){
  promptBox.style.height='auto';promptBox.style.height=promptBox.scrollHeight+'px';
}
function notice(text){
  $('notice').hidden=!text;$('notice').textContent=text||'';
}
function controls(){
  const busy=!!ui.active,c=ui.chat;
  const locked=busy||ui.submitting||c?.blocked;
  $('stop').textContent=vendor.value==='antigravity'?'停止等待':'停止生成';
  $('send').hidden=busy;$('stop').hidden=!busy;
  $('send').disabled=!!locked||!promptBox.value.trim()||!model.value;
  $('stop').disabled=ui.submitting;
  $('attach').disabled=ui.submitting||!!c?.blocked;
  for(const b of $('file-list').querySelectorAll('button'))b.disabled=ui.submitting;
  vendor.disabled=!!locked;model.disabled=!!locked||!model.value;
  $('refresh').disabled=!!locked;
  $('remove').disabled=!!busy;
  project.disabled=!!c||ui.submitting;
  effort.disabled=!!locked||effort.options.length<2;
  $('indexed').hidden=!c?.indexed;
  if(c?.indexed)$('indexed').href='/?thread='+encodeURIComponent(c.indexed);
  $('fork-box').hidden=!c?.seed?.canFork||vendor.value!=='codex'||busy;
  $('fork').disabled=!!locked;
  const last=c?.turns.filter(t=>t.status==='done').at(-1);
  const switching=(last?.source||c?.seed?.source);
  $('context').textContent=busy?'正在接收回复…':switching&&switching!==vendor.value?'将接力到 '+names[vendor.value]:
    c?.seed&&!last?($('fork').checked?'创建原生分支':'发送前确认续聊方式'):last?'自动衔接上下文':'';
  phoneSummary();
}
function choose(){
  const src=vendor.value,entry=ui.catalog[src];
  const options=selectModels(entry);
  project.title=src==='antigravity'?'关联项目用于记忆匹配，新对话位于 Antigravity 专属项目':project.value;
  const loading=!entry||['running','queued'].includes(entry.status);
  model.replaceChildren(...options);
  if(!options.length)model.append(new Option(loading?'正在读取模型…':'暂无模型',''));
  if(options.some(o=>o.value===ui.selected[src]))model.value=ui.selected[src];
  chooseEffort();
  $('vendor-icon').replaceChildren(icon(src));
  window.accountLimits?.render();
  const unavailable=ui.chat?.blocked?'原始会话已关闭共享或不可用，不能继续发送。':'';
  notice(unavailable||entry?.error||(loading&&ui.external?'Docker 部署需要在宿主机运行 python host_worker.py。':''));
  controls();
}
let refreshTimer,refreshStarted=0;
async function sidebar(){
  const query=++ui.query;
  const data=await api('chat?q='+encodeURIComponent($('query').value));
  if(query!==ui.query)return;
  ui.external=data.external;
  const entries=data.items.map(c=>{
    const b=button(c.title,guard(()=>openChat(c.id)),'');
    b.setAttribute('aria-current',String(c.id===ui.chat?.id));b.title=c.title;
    b.append(draw('small','',running(c)?'回复中':time(c.updated)));
    return b;
  });
  $('chats').replaceChildren(...(entries.length?entries:[draw('p','empty',$('query').value?'未找到网页对话':'发送第一条消息后，对话会保存在这里。')]));
  const changed=JSON.stringify(ui.catalog)!==JSON.stringify(data.sources);
  ui.catalog=data.sources;
  clearTimeout(refreshTimer);
  const waiting=Object.values(data.sources).some(r=>['queued','running'].includes(r.status));
  if(waiting&&Date.now()-refreshStarted<105000)refreshTimer=setTimeout(guard(sidebar),1500);
  else if(waiting)return notice('模型列表更新超时，请检查服务并刷新模型。');
  if(changed)choose();
}
async function refreshModels(force){
  refreshStarted=Date.now();
  await ask({op:'models',force});
  await sidebar();
}
function welcome(){
  const card=draw('section','welcome'),img=draw('img');img.src='/mark.svg';img.alt='';
  const actions=draw('div');
  actions.append(button('从历史继续',guard(picker),'button','chats'),
    button('选择模型',()=>{if(phone.matches)return showSheet();try{model.showPicker();}catch{model.focus();}},'button'));
  card.append(img,draw('h2','','从哪里开始？'),draw('p','','用 Codex 或 Antigravity 继续上次的工作。'),actions);
  return card;
}
function originCard(c){
  const box=draw('div','seed');
  if(c.parent)box.append(link('/chat?id='+c.parent,'查看上一级对话 ↗'));
  if(c.seed){
    box.append(draw('p','',names[c.seed.source]+' · '+c.seed_end+' 条原始消息'),draw('strong','',c.seed.title));
    if(c.seed.summary)box.append(draw('p','',c.seed.summary));
    box.append(link('/?thread='+c.tid,'查看原始记录 ↗'));
    if(!c.turns.length)box.append(draw('p','','同客户端可续接原会话，跨端使用历史副本。发送前会提示具体方式。'));
  }
  return box;
}
function drawTurn(t,last,previous){
  const area=$('timeline');
  if(previous&&(previous.source!==t.source||previous.model!==t.model)){
    const line=draw('div','switch');line.append(draw('b','','切换至 '+names[t.source]+' · '+t.model));area.append(line);
  }
  area.append(draw('div','question',t.question));
  if(t.files?.length)area.append(pastFiles(t));
  const card=draw('article','turn'),head=draw('div','turn-head'),avatar=draw('div','avatar '+t.source);
  avatar.append(icon(t.source));
  const route=draw('span','',running(t)?'':t.mode==='start'&&!ui.chat.tid&&t.seq===1?'新会话':label[t.mode]);
  head.append(avatar,draw('strong','',names[t.source]),draw('span','',t.model+(t.effort&&!t.model.endsWith('-'+t.effort)?' · '+t.effort:'')),
    route,draw('time','',time(t.stamp)));
  card.append(head);area.append(card);
  if(running(t)){
    const output=draw('div','streaming',t.answer||'正在连接…');
    card.append(output);stream(t,output,route);return;
  }
  if(t.web)card.append(webResult(t));
  if(t.answer){
    card.append(prose(t.answer));
    const sources=draw('div','web-result'),seen=new Set();
    for(const match of t.answer.matchAll(/https?:\/\/[^\s<>"'\x60，。！？、；（）【】]+/gi)){
      try{
        const url=new URL(match[0].replace(/[.,;!?)\]}]+$/,''));
        if(url.username||url.password||!url.hostname.includes('.')||seen.has(url.href))continue;
        seen.add(url.href);
        const a=link(url.href,'↗ '+url.hostname);a.title=url.href;a.target='_blank';a.rel='noopener noreferrer';
        sources.append(a);
        if(seen.size===6)break;
      }catch{}
    }
    if(seen.size)card.append(sources);
  }
  if(t.status==='failed')card.append(draw('p','warning',t.error));
  if(t.status==='stopped')card.append(draw('p','stamp','网页已停止等待。请在客户端检查任务是否仍在运行。'));
  const tools=draw('div','toolrow');
  if(t.answer)tools.append(button('复制',()=>copyText(t.answer),'','copy'));
  if(t.status==='done'){
    tools.append(button('从这里分支',guard(()=>branch(t.seq)),''));
    if(last)tools.append(button('重新生成',guard(async()=>{
      if(!model.value||ui.submitting)return;
      if(await dialog('在新分支重新生成？',[draw('p','','使用 '+model.value+' 重新回答，当前版本将保留。')],'重新生成')){
        const src=vendor.value,key=model.value,level=effort.value;
        const files=await replayFiles(t);
        if(!files)return;
        await branch(t.seq-1);setFiles(files);
        vendor.value=src;ui.selected[src]=key;choose();chooseEffort(level);
        promptBox.value=t.question;resize();await send();
      }
    }),''));
  }else if(last){
    tools.append(button('重试',guard(()=>retry(t,false)),''));
    if(t.mode!=='start'&&t.mode!=='auto_copy')tools.append(button('使用上下文副本重试',guard(()=>retry(t,true)),''));
  }
  card.append(tools);
}
function stream(t,output,route){
  ui.active=t.id;
  const es=new EventSource('/api/chat/events?turn='+t.id);
  ui.stream=es;
  let buffer='',errors=0;
  es.onmessage=e=>{
    if(ui.stream!==es)return;
    errors=0;
    const r=JSON.parse(e.data),bottom=flow.scrollHeight-flow.scrollTop-flow.clientHeight<105;
    buffer=buffer.slice(0,r.offset)+r.text;
    if(running(r))notice(r.error);
    if(r.mode==='auto_fork'||r.mode==='auto_copy')route.textContent=label[r.mode];
    output.textContent=buffer||(r.status==='queued'?'等待模型…':'正在生成…');
    if(bottom)flow.scrollTop=flow.scrollHeight;
    if(!running(r)){
      es.close();ui.stream=null;ui.active=null;
      window.accountLimits?.refresh(t.source);
      guard(()=>openChat(ui.chat.id,true))();
    }
  };
  es.onerror=()=>{
    if(ui.stream!==es||++errors<3)return;
    es.close();ui.stream=null;ui.active=null;controls();
    notice('连接已断开，刷新页面可查看已保存的进度。');
  };
}
function render(c){
  ui.stream?.close();ui.stream=null;ui.active=null;
  ui.chat=c;
  $('title').textContent=c?.title||'新对话';
  document.title=$('title').textContent+' · ai-memory';
  $('rename').hidden=$('remove').hidden=!c;
  const area=$('timeline');area.replaceChildren();
  if(c?.seed||c?.parent)area.append(originCard(c));
  if(!c?.turns.length&&!c?.seed)area.append(welcome());
  c?.turns.forEach((t,i)=>drawTurn(t,i===c.turns.length-1,c.turns[i-1]));
  choose();resize();
}
async function openChat(id,keep=false){
  const epoch=++ui.epoch;
  const c=id?await api('chat?id='+encodeURIComponent(id)):null;
  if(epoch!==ui.epoch)return;
  const bottom=flow.scrollHeight-flow.scrollTop-flow.clientHeight<110;
  const scroll=flow.scrollTop;
  if(c?.project&&![...project.options].some(x=>x.value===c.project))project.add(new Option(projectName(c.project),c.project));
  project.value=c?.project||'';
  project.title=project.value;
  document.body.classList.remove('open');
  if(!keep){
    const last=c?.turns.at(-1);
    vendor.value=last?.source||c?.seed?.source||vendor.value;
    if(last){
      ui.selected[last.source]=last.model;
      if(last.effort||last.source==='codex')strength.set(last.source+'/'+last.model,last.effort);
    }
    $('fork').checked=false;promptBox.value='';setFiles([]);
  }
  render(c);
  window.history.replaceState(null,'',c?'/chat?id='+c.id:'/chat');
  flow.scrollTop=keep&&!bottom?scroll:flow.scrollHeight;
  await sidebar();
}
async function branch(end){
  const result=await ask({op:'create',parent:ui.chat.id,end});
  await openChat(result.chat);
  promptBox.focus();
}
async function fromHistory(tid){
  const result=await ask({op:'create',tid});
  await openChat(result.chat);
}
async function picker(){
  const q=draw('input'),box=draw('div');box.id='choices';
  q.placeholder='搜索已共享的历史对话';q.maxLength=200;q.type='search';
  const d=$('popup');let version=0;
  async function lookup(){
    const key=++version;
    const result=await api('threads?shared=1&limit=80&q='+encodeURIComponent(q.value));
    if(key!==version)return;
    const rows=result.items.filter(r=>r.shared).map(r=>{
      const b=button(r.title,guard(async()=>{d.close();await fromHistory(r.id); }),'pick');
      b.append(draw('small','',names[r.source]+' · '+time(r.updated)));return b;
    });
    box.replaceChildren(...(rows.length?rows:[draw('p','stamp','没有匹配的已共享对话')]));
  }
  let timer;
  q.oninput=()=>{clearTimeout(timer);timer=setTimeout(guard(lookup),230);};
  q.onkeydown=e=>{if(e.key==='Enter')e.preventDefault();};
  dialog('从历史继续',[q,box,link('/','浏览全部历史 ↗')],'');
  await lookup();
}
async function confirmation(r,key){
  const points=['将本轮消息发送给 '+names[r.source]+' 的 '+key+'，消耗当前登录账号的额度。'];
  if(r.direct){
    points.push('将优先续接原生会话。项目操作受客户端权限设置约束。');
    if(r.source==='codex')points.push('原会话被占用时会自动创建原生分支，可能继承工具上下文。分支不可用时改用历史摘要和问答副本。');
  }
  else if(r.fork)points.push('将从 Codex 完整原生历史创建独立分支，可能包含网页中未显示的工具上下文。');
  else if(r.history&&!r.direct)points.push('使用所选历史的摘要、近期消息和较早的重点摘录。');
  if(r.cross)points.push('包括另一客户端已生成的对话内容。切回曾用过的模型时会补充中间的消息。');
  points.push('已发送内容无法撤回。');
  return dialog('确认发送范围',points.map(text=>draw('p','',text)),'确认并发送');
}
async function retry(t,fresh){
  const files=await replayFiles(t);
  if(!files)return;
  setFiles(files);
  promptBox.value=t.question;resize();
  $('fork').checked=t.mode==='fork'&&!fresh;
  await send(fresh);
}
async function send(fresh=false){
  if(ui.submitting||ui.active||!promptBox.value.trim()||!model.value||ui.chat?.blocked)return;
  const args={op:'send',source:vendor.value,model:model.value,question:promptBox.value,
    effort:effort.value,fork:!$('fork-box').hidden&&$('fork').checked,
    fresh,after:ui.chat?.turns.length||0};
  const draft=draftFiles,chatId=ui.chat?.id;
  ui.submitting=true;controls();
  try{
    if(draft.length){
      $('upload-state').hidden=false;
      args.files=await Promise.all(draft.map(encodeFile));
      if(chatId!==ui.chat?.id||draft!==draftFiles)return;
    }
    if(chatId)args.chat=chatId;
    else args.project=project.value;
    let result=await ask(args);
    if(ui.chat?.id!==chatId||draft!==draftFiles)return;
    if(result.confirm){
      if(!await confirmation(result,model.selectedOptions[0].text+(args.effort?' · '+args.effort:'')))return;
      result=await ask({...args,confirm:true});
    }
    if(phone.matches)hideIntro();
    if(ui.chat?.id!==chatId||draft!==draftFiles)return;
    if(draft.length)setFiles([]);
    if(promptBox.value===args.question)promptBox.value='';
    $('fork').checked=false;
    await openChat(result.chat,true);
    flow.scrollTop=flow.scrollHeight;
  }finally{$('upload-state').hidden=true;ui.submitting=false;controls();}
}
control('send',()=>send());
control('stop',async()=>{if(ui.active)await ask({op:'stop',turn:ui.active});});
control('refresh',()=>refreshModels(true));
control('new',async()=>{await openChat(null);promptBox.focus();});
control('history',picker);
control('rename',async()=>{
  if(sheet.open)sheet.close();
  const title=draw('input');title.value=ui.chat.title;title.maxLength=120;
  if(await dialog('重命名网页对话',[title],'保存')){
    await ask({op:'rename',chat:ui.chat.id,title:title.value});
    await openChat(ui.chat.id,true);
  }
});
control('remove',async()=>{
  if(sheet.open)sheet.close();
  if(await dialog('删除这条网页对话？',[draw('p','','删除本地网页记录及其检索索引，保留原始历史、独立分支及客户端自行保存的会话。')],'删除')){
    await ask({op:'delete',chat:ui.chat.id});await openChat(null);
  }
});
control('rail-toggle',()=>document.body.classList.toggle(phone.matches||matchMedia('(max-width:800px)').matches?'open':'narrow'));
control('shade',()=>document.body.classList.remove('open'));
let timer;
$('query').oninput=()=>{clearTimeout(timer);timer=setTimeout(guard(sidebar),220);};
project.onchange=()=>{project.title=project.value;controls();};
effort.onchange=()=>{strength.set(tierKey(),effort.value);chooseEffort();phoneSummary();};
vendor.onchange=()=>{$('fork').checked=false;choose();};
model.onchange=()=>{ui.selected[vendor.value]=model.value;chooseEffort();controls();};
$('fork').onchange=controls;
promptBox.oninput=()=>{resize();controls();};
promptBox.onkeydown=guard(async e=>{
  if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing&&e.keyCode!==229){e.preventDefault();await send();}
});
guard(async()=>{
  const args=new URLSearchParams(location.search);
  const data=await api('status');
  for(const p of data.projects)if(p.project){
    const option=new Option(projectName(p.project),p.project);
    option.title=p.project;project.add(option);
  }
  render(null);
  await refreshModels(false);
  if(args.get('from'))await fromHistory(args.get('from'));
  else if(args.get('id'))await openChat(args.get('id'));
})()
