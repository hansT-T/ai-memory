'use strict';
const state={q:''};
const promptBox=$('prompt'),vendor=$('vendor'),model=$('model'),project=$('project'),flow=$('flow');
const ask=a=>api('chat',a);
const online=$('online'),terms=$('terms');
function lookup(value=''){
  online.checked=!!value;
  terms.hidden=!value;
  terms.value=value;
}
online.onchange=()=>{terms.hidden=!online.checked;if(online.checked)terms.focus();};
function webResult(t){
  const row=draw('div','web-result');
  if(t.web.searched)row.append(draw('span','','模型已发起搜索'));
  for(const page of t.web.pages||[]){
    try{
      const u=new URL(page.url);
      if(!['http:','https:'].includes(u.protocol)||u.username||u.password)continue;
      const label=(page.ok?'已读取 · ':'读取失败 · ')+(t.query&&u.hostname==='www.bing.com'?'Bing 搜索':u.hostname);
      const a=link(u.href,label);
      a.title=u.href;a.target='_blank';a.rel='noopener noreferrer';row.append(a);
    }catch{}
  }
  return row;
}
const effort=$('effort'),share=$('share'),strength=new Map();
const tierKey=()=>vendor.value+'/'+model.value;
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
const label={start:'上下文副本',fork:'原生分支',resume:'原生续聊',copy:'分支记录'};
const ui={catalog:{},chat:null,stream:null,active:null,submitting:false,selected:{},epoch:0,query:0};
const link=(target,text)=>{const a=draw('a','',text);a.href=target;return a;};
const guard=fn=>async(...args)=>{try{await fn(...args);}catch(e){toast(e.message);}};
const control=(id,fn)=>$(id).onclick=guard(fn);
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
  $('send').hidden=busy;$('stop').hidden=!busy;
  $('send').disabled=!!locked||!promptBox.value.trim()||!model.value;
  $('stop').disabled=ui.submitting;
  vendor.disabled=!!locked;model.disabled=!!locked||!model.value;
  $('refresh').disabled=!!locked;
  $('remove').disabled=!!busy;
  project.disabled=!!c||ui.submitting;
  effort.disabled=!!locked||effort.options.length<2;
  share.disabled=online.disabled=terms.disabled=!!locked;
  $('indexed').hidden=!c?.indexed;
  if(c?.indexed)$('indexed').href='/?thread='+encodeURIComponent(c.indexed);
  $('notes-box').hidden=!ui.recall;
  $('fork-box').hidden=!c?.seed?.canFork||vendor.value!=='codex'||busy;
  $('notes').disabled=$('fork').disabled=!!locked;
  const last=c?.turns.filter(t=>t.status==='done').at(-1);
  const switching=(last?.source||c?.seed?.source);
  $('context').textContent=busy?'正在接收回复…':switching&&switching!==vendor.value?'将接力到 '+names[vendor.value]:
    c?.seed&&!last?($('fork').checked?'使用原生历史':'使用历史副本'):last?'自动衔接上下文':'';
}
function choose(){
  const src=vendor.value,entry=ui.catalog[src];
  const options=selectModels(entry);
  const loading=!entry||['running','queued'].includes(entry.status);
  model.replaceChildren(...options);
  if(!options.length)model.append(new Option(loading?'正在读取模型…':'暂无模型',''));
  if(options.some(o=>o.value===ui.selected[src]))model.value=ui.selected[src];
  chooseEffort();
  $('vendor-icon').replaceChildren(icon(src));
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
    button('选择模型',()=>{try{model.showPicker();}catch{model.focus();}},'button'));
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
    if(!c.turns.length)box.append(draw('p','','发送时自动选取近期消息与摘要，原始对话保持不变。'));
  }
  return box;
}
function drawTurn(t,last,previous){
  const area=$('timeline');
  if(previous&&(previous.source!==t.source||previous.model!==t.model)){
    const line=draw('div','switch');line.append(draw('b','','切换至 '+names[t.source]+' · '+t.model));area.append(line);
  }
  area.append(draw('div','question',t.question));
  const card=draw('article','turn'),head=draw('div','turn-head'),avatar=draw('div','avatar '+t.source);
  avatar.append(icon(t.source));
  head.append(avatar,draw('strong','',names[t.source]),draw('span','',t.model+(t.effort&&!t.model.endsWith('-'+t.effort)?' · '+t.effort:'')),
    draw('span','',running(t)?'':t.mode==='start'&&!ui.chat.tid&&t.seq===1?'新会话':label[t.mode]),draw('time','',time(t.stamp)));
  card.append(head);area.append(card);
  if(running(t)){
    const output=draw('div','streaming',t.answer||'正在连接…');
    card.append(output);stream(t,output);return;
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
  if(t.status==='stopped')card.append(draw('p','stamp','已停止生成，未完成的回复不会用作上下文。'));
  const tools=draw('div','toolrow');
  if(t.answer)tools.append(button('复制',()=>copyText(t.answer),'','copy'));
  if(t.status==='done'){
    tools.append(button('存为记忆',guard(()=>saveNote(t)),''));
    tools.append(button('从这里分支',guard(()=>branch(t.seq)),''));
    if(last)tools.append(button('重新生成',guard(async()=>{
      if(!model.value||ui.submitting)return;
      if(await dialog('在新分支重新生成？',[draw('p','','使用 '+model.value+' 重新回答，当前版本将保留。')],'重新生成')){
        const src=vendor.value,key=model.value,level=effort.value;
        await branch(t.seq-1);
        vendor.value=src;ui.selected[src]=key;choose();chooseEffort(level);
        lookup(t.query);promptBox.value=t.question;resize();await send();
      }
    }),''));
  }else if(last){
    tools.append(button('重试',guard(()=>retry(t,false)),''));
    if(t.mode!=='start')tools.append(button('使用上下文副本重试',guard(()=>retry(t,true)),''));
  }
  card.append(tools);
}
function stream(t,output){
  ui.active=t.id;
  const es=new EventSource('/api/chat/events?turn='+t.id);
  ui.stream=es;
  let buffer='',errors=0;
  es.onmessage=e=>{
    if(ui.stream!==es)return;
    errors=0;
    const r=JSON.parse(e.data),bottom=flow.scrollHeight-flow.scrollTop-flow.clientHeight<105;
    buffer=buffer.slice(0,r.offset)+r.text;
    output.textContent=buffer||(t.query?'正在联网检索并生成回复…':r.status==='queued'?'等待模型…':'正在生成…');
    if(bottom)flow.scrollTop=flow.scrollHeight;
    if(!running(r)){
      es.close();ui.stream=null;ui.active=null;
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
    lookup();
    share.checked=c?.shared??true;
    $('notes').checked=ui.recall&&(!last||!!last.notes);
    $('fork').checked=false;promptBox.value='';
  }else if(c?.indexed)share.checked=c.shared;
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
async function saveNote(t){
  const c=ui.chat,title=draw('input'),body=draw('textarea'),label=draw('label'),share=draw('input');
  title.maxLength=220;title.value=t.question.split('\n')[0].slice(0,90);
  body.maxLength=80000;body.value=t.answer.slice(0,80000);
  share.type='checkbox';label.append(share,' 允许两个客户端通过 MCP 检索这条记忆');
  if(await dialog('存为长期记忆',[title,body,label],'保存')){
    await api('memory',{title:title.value,body:body.value,project:c.project,thread_id:c.indexed||c.tid||null,shared:share.checked});
    toast('已保存到记忆库');
  }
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
  if(r.query)points.push('将以下公开关键词发给 Bing 搜索，不附带记忆或聊天历史。');
  for(const url of r.urls||[])points.push('读取公开链接（可能重定向） '+url);
  if(r.fork)points.push('将从 Codex 完整原生历史创建独立分支，可能包含网页中未显示的工具上下文。');
  else if(r.history)points.push('使用所选历史的摘要、近期消息和较早的重点摘录。');
  if(r.cross)points.push('包括另一客户端已生成的对话内容。切回曾用过的模型时会补充中间的消息。');
  if(r.notes)points.push('按共享范围检索最多 3 条相关历史或记忆，可能来自其他对话和客户端。关联项目时还可附带最多 8 条项目记忆。');
  if(share.checked)points.push('已完成的真实问答将共享给记忆库和 MCP，并遵循后台整理设置。');
  points.push('同一对话的历史和记忆授权会保留。公开链接和 Bing 搜索逐次确认。已发送内容无法撤回。');
  const content=points.map(text=>draw('p','',text));
  const input=draw('input');
  if(r.query){
    input.value=r.query;input.maxLength=160;input.setAttribute('aria-label','核对公开搜索词');
    content.splice(2,0,input,draw('p','stamp','清空搜索词可跳过本轮 Bing 搜索。不要发送个人信息或凭据。'));
  }
  if(!await dialog('确认发送范围',content,'确认并发送'))return false;
  r.query=input.value.trim();
  return true;
}
async function retry(t,fresh){
  lookup(t.query);
  promptBox.value=t.question;resize();
  $('fork').checked=t.mode==='fork'&&!fresh;
  await send(fresh);
}
async function send(fresh=false){
  if(ui.submitting||ui.active||!promptBox.value.trim()||!model.value||ui.chat?.blocked)return;
  const args={op:'send',source:vendor.value,model:model.value,question:promptBox.value.trim(),
    effort:effort.value,share:share.checked,notes:ui.recall&&$('notes').checked,fork:!$('fork-box').hidden&&$('fork').checked,
    fresh,after:ui.chat?.turns.length||0};
  const explicit=/^(?:请|帮我|请帮我)?(?:联网搜索|上网查一下|联网查询|搜索一下|搜一下|web search)\s*[:：]?\s*/i;
  const hasUrl=/https?:\/\//i.test(args.question);
  if((online.checked&&terms.value.trim())||(!hasUrl&&(online.checked||explicit.test(args.question)))){
    args.query=terms.value.trim()&&online.checked?terms.value.trim():args.question.replace(explicit,'').slice(0,160);
    if(!args.query)return toast('请填写公开搜索词');
  }
  ui.submitting=true;controls();
  try{
    if(!ui.chat){
      const created=await ask({op:'create',project:project.value});
      await openChat(created.chat,true);
    }
    args.chat=ui.chat.id;
    let result=await ask(args);
    if(result.confirm){
      if(!await confirmation(result,model.selectedOptions[0].text+(args.effort?' · '+args.effort:'')))return;
      result=await ask({...args,query:result.query,confirm:true});
    }
    if(ui.chat?.id!==result.chat)return;
    if(promptBox.value.trim()===args.question){promptBox.value='';lookup();}
    $('fork').checked=false;
    await openChat(result.chat,true);
    flow.scrollTop=flow.scrollHeight;
  }finally{ui.submitting=false;controls();}
}
control('send',()=>send());
control('stop',async()=>{if(ui.active)await ask({op:'stop',turn:ui.active});});
control('refresh',()=>refreshModels(true));
control('new',async()=>{await openChat(null);promptBox.focus();});
control('history',picker);
control('rename',async()=>{
  const title=draw('input');title.value=ui.chat.title;title.maxLength=120;
  if(await dialog('重命名网页对话',[title],'保存')){
    await ask({op:'rename',chat:ui.chat.id,title:title.value});
    await openChat(ui.chat.id,true);
  }
});
control('remove',async()=>{
  if(await dialog('删除这条网页对话？',[draw('p','','删除本地网页记录及其检索索引，保留原始历史、独立分支及客户端自行保存的会话。')],'删除')){
    await ask({op:'delete',chat:ui.chat.id});await openChat(null);
  }
});
control('rail-toggle',()=>document.body.classList.toggle(matchMedia('(max-width:800px)').matches?'open':'narrow'));
control('shade',()=>document.body.classList.remove('open'));
let timer;
$('query').oninput=()=>{clearTimeout(timer);timer=setTimeout(guard(sidebar),220);};
project.onchange=()=>{project.title=project.value;controls();};
effort.onchange=()=>{strength.set(tierKey(),effort.value);chooseEffort();};
share.onchange=guard(async()=>{
  const c=ui.chat;
  if(!c?.indexed)return;
  const enabled=share.checked;
  share.disabled=true;
  try{
    if(enabled&&!await dialog('共享这条网页对话？',[draw('p','','已完成的问答将对两个客户端、记忆检索和已开启的后台整理可见。')],'共享'))return;
    await api('thread',{id:c.indexed,shared:enabled});
    c.shared=enabled;
    toast(enabled?'已共享本对话':'已停止共享本对话');
  }finally{
    if(c===ui.chat){share.checked=c.shared;controls();}
  }
});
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
  ui.recall=!!data.options.recall;
  for(const p of data.projects)if(p.project){
    const option=new Option(projectName(p.project),p.project);
    option.title=p.project;project.add(option);
  }
  $('notes').checked=ui.recall;
  render(null);
  await refreshModels(false);
  if(args.get('from'))await fromHistory(args.get('from'));
  else if(args.get('id'))await openChat(args.get('id'));
})()
