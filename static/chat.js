'use strict';
const state={q:''};
const promptBox=$('prompt'),vendor=$('vendor'),model=$('model'),project=$('project'),flow=$('flow');
const ask=a=>api('chat',a);
const running=t=>t&&['queued','running'].includes(t.status);
const folder=$('workspace-select');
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
  folder.disabled=!!locked;
  folder.title=ui.roots?.[folder.value]||'选择已登记的编程项目';
  $('diff').hidden=!folder.value;
  $('disclaimer').textContent=folder.value?'项目操作逐项批准 · 结果将发给所选模型 · 使用现有账号额度':'仅文本对话 · 使用所选账号额度 · 不执行终端命令';
  $('notes-box').hidden=!project.value||!!folder.value&&ui.roots?.[folder.value]!==project.value;
  $('fork-box').hidden=!c?.seed?.canFork||vendor.value!=='codex'||busy||!!folder.value;
  $('notes').disabled=$('fork').disabled=!!locked;
  const last=c?.turns.filter(t=>t.status==='done').at(-1);
  const switching=(last?.source||c?.seed?.source);
  $('context').textContent=busy?'正在接收回复…':switching&&switching!==vendor.value?'将接力到 '+names[vendor.value]:
    c?.seed&&!last?($('fork').checked?'使用原生历史':'使用历史副本'):last?'自动衔接上下文':'';
  if(c?.turns.at(-1)?.status==='approval'){
    $('context').textContent='等待你的审批';
    $('stop').hidden=true;
  }
}
function choose(){
  const src=vendor.value,entry=ui.catalog[src];
  const options=Object.entries(entry?.models||{});
  const loading=!entry||['running','queued'].includes(entry.status);
  model.replaceChildren(...options.map(([key,name])=>new Option(name,key)));
  if(!options.length)model.append(new Option(loading?'正在读取模型…':'暂无模型',''));
  if(options.some(([k])=>k===ui.selected[src]))model.value=ui.selected[src];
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
  const current=folder.value;
  ui.roots=data.workspaces;
  folder.replaceChildren(new Option('纯聊天',''),...Object.entries(ui.roots).map(([key,path])=>{
    const option=new Option('编程 · '+projectName(path),key);option.title=path;return option;
  }));
  if(ui.roots[current])folder.value=current;
  controls();
  const entries=data.items.map(c=>{
    const b=button(c.title,guard(()=>openChat(c.id)),'');
    b.setAttribute('aria-current',String(c.id===ui.chat?.id));b.title=c.title;
    b.append(draw('small','',c.status==='approval'?'待审批':running(c)?'回复中':time(c.updated)));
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
  head.append(avatar,draw('strong','',names[t.source]),draw('span','',t.model),
    draw('span','',t.workspace?'项目编程':running(t)?'':t.mode==='start'&&!ui.chat.tid&&t.seq===1?'新会话':label[t.mode]),draw('time','',time(t.stamp)));
  card.append(head);area.append(card);
  if(t.workspace){
    card.append(draw('p','workpath',t.folder));
    t.steps.forEach(step=>card.append(stepCard(t,step)));
    if(t.status==='approval'){ui.active=t.id;return;}
  }
  if(running(t)){
    const output=draw('div','streaming',t.answer||'正在连接…');
    card.append(output);stream(t,output);return;
  }
  if(t.answer)card.append(prose(t.answer));
  if(t.status==='failed')card.append(draw('p','warning',t.error));
  if(t.status==='stopped')card.append(draw('p','stamp',t.workspace?'本轮已停止。已执行的操作仍然保留。':'已停止生成，未完成的回复不会用作上下文。'));
  const tools=draw('div','toolrow');
  if(t.answer)tools.append(button('复制',()=>copyText(t.answer),'','copy'));
  if(t.status==='done'){
    tools.append(button('存为记忆',guard(()=>saveNote(t)),''));
    tools.append(button('从这里分支',guard(()=>branch(t.seq)),''));
    if(last)tools.append(button('重新生成',guard(async()=>{
      if(!model.value||ui.submitting)return;
      if(await dialog('在新分支重新生成？',[draw('p','','使用 '+model.value+' 重新回答，当前版本将保留。')],'重新生成')){
        const src=vendor.value,key=model.value,workspace=folder.value;
        await branch(t.seq-1);
        folder.value=workspace;
        vendor.value=src;ui.selected[src]=key;choose();
        promptBox.value=t.question;resize();await send();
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
    output.textContent=buffer||(t.workspace?'正在处理项目任务…':r.status==='queued'?'等待模型…':'正在生成…');
    if(bottom)flow.scrollTop=flow.scrollHeight;
    if(!running(r)){
      es.close();ui.stream=null;ui.active=null;
      guard(async()=>{await openChat(ui.chat.id,true);if(r.status==='approval')flow.scrollTop=flow.scrollHeight;})();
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
  const oldProject=project.value;
  if(c?.project&&![...project.options].some(x=>x.value===c.project))project.add(new Option(projectName(c.project),c.project));
  project.value=c?.project||'';
  project.title=project.value;
  document.body.classList.remove('open');
  if(!keep){
    const last=c?.turns.at(-1);
    folder.value=ui.roots?.[last?.workspace]?last.workspace:'';
    vendor.value=last?.source||c?.seed?.source||vendor.value;
    if(last)ui.selected[last.source]=last.model;
    $('notes').checked=last?!!last.notes:!!project.value&&ui.recall;
    $('fork').checked=false;promptBox.value='';
  }else if(oldProject!==project.value)$('notes').checked=false;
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
    await api('memory',{title:title.value,body:body.value,project:c.project,thread_id:c.tid||null,shared:share.checked});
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
function confirmation(r,key){
  const points=['将本轮消息发送给 '+names[r.source]+' 的 '+key+'，消耗当前登录账号的额度。'];
  if(r.fork)points.push('将从 Codex 完整原生历史创建独立分支，可能包含网页中未显示的工具上下文。');
  else if(r.history)points.push('使用所选历史的摘要、近期消息和较早的重点摘录。');
  if(r.cross)points.push('包括另一客户端已生成的对话内容。切回曾用过的模型时会补充中间的消息。');
  if(r.notes)points.push('还将附带同项目最多 8 条已共享记忆，可能来自另一客户端。');
  if(r.folder)points.push('工作目录为 '+r.folder+'。每个操作均需单独批准。批准后文件内容或命令输出会发送给本轮模型，最终回复可能在切换客户端时作为上下文传递。');
  points.push('本网页对话内再次向该客户端发送同类内容时不再提示。已发送内容无法撤回。');
  return dialog('确认发送范围',points.map(text=>draw('p','',text)),'确认并发送');
}
async function retry(t,fresh){
  promptBox.value=t.question;resize();
  $('fork').checked=t.mode==='fork'&&!fresh;
  await send(fresh);
}
async function send(fresh=false){
  if(ui.submitting||ui.active||!promptBox.value.trim()||!model.value||ui.chat?.blocked)return;
  const args={op:'send',source:vendor.value,model:model.value,question:promptBox.value.trim(),
    workspace:folder.value,notes:!$('notes-box').hidden&&$('notes').checked,fork:!$('fork-box').hidden&&$('fork').checked,
    fresh,after:ui.chat?.turns.length||0};
  ui.submitting=true;controls();
  try{
    if(!ui.chat){
      const created=await ask({op:'create',project:project.value});
      await openChat(created.chat,true);
    }
    args.chat=ui.chat.id;
    let result=await ask(args);
    if(result.confirm){
      if(!await confirmation(result,args.model))return;
      result=await ask({...args,confirm:true});
    }
    if(ui.chat?.id!==result.chat)return;
    if(promptBox.value.trim()===args.question)promptBox.value='';
    $('fork').checked=false;
    await openChat(result.chat,true);
    flow.scrollTop=flow.scrollHeight;
  }finally{ui.submitting=false;controls();}
}
control('send',()=>send());
folder.onchange=()=>{$('fork').checked=false;controls();};
control('work-help',()=>dialog('登记可信项目',[
  draw('p','','在宿主机的 ai-memory 源码目录运行以下命令，将示例路径替换为项目的实际路径。'),
  draw('pre','log','python3 workspace.py add "/path/to/project"'),
  draw('p','','刷新后，在“纯聊天”下拉菜单里选择工作目录。工作目录与右上角的记忆关联项目相互独立。移除登记请将 add 换成 remove。'),
  draw('p','warning','仅登记可信项目。测试及构建命令可运行项目脚本，具有宿主机当前用户的权限。')
],''));
control('diff',async()=>{
  const key=folder.value;
  if(!key)return;
  const result=draw('div','', '正在读取 Git 工作区…');
  $('popup').classList.add('wide');
  const closed=dialog('Git Diff',[draw('p','workpath',ui.roots[key]+' · 仅本地查看'),result],'');
  closed.then(()=>$('popup').classList.remove('wide'));
  const {diff}=await ask({op:'diff',workspace:key});
  for(let i=0;i<120&&result.isConnected&&$('popup').open;i++){
    await new Promise(done=>setTimeout(done,500));
    const r=await ask({op:'read_diff',diff});
    if(r.status==='done'){result.replaceChildren(diffView(r.text));return;}
  }
  result.textContent='读取超时，请检查宿主机进程后重试。';
});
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
  if(await dialog('删除这条网页对话？',[draw('p','','删除本地网页记录和关联关系，保留原始历史、独立分支及客户端自行保存的会话。')],'删除')){
    await ask({op:'delete',chat:ui.chat.id});await openChat(null);
  }
});
control('rail-toggle',()=>document.body.classList.toggle(matchMedia('(max-width:800px)').matches?'open':'narrow'));
control('shade',()=>document.body.classList.remove('open'));
let timer;
$('query').oninput=()=>{clearTimeout(timer);timer=setTimeout(guard(sidebar),220);};
project.onchange=()=>{project.title=project.value;$('notes').checked=!!project.value&&ui.recall;controls();};
vendor.onchange=()=>{$('fork').checked=false;choose();};
model.onchange=()=>{ui.selected[vendor.value]=model.value;controls();};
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
  render(null);
  await refreshModels(false);
  if(args.get('from'))await fromHistory(args.get('from'));
  else if(args.get('id'))await openChat(args.get('id'));
})()

function diffView(text){
  const pre=draw('pre','log diff-view');
  const lines=text.split('\n');
  if(lines.length>4500){pre.textContent=text;return pre;}
  for(const line of lines){
    const cls=line.startsWith('+')?'inserted':line.startsWith('-')?'removed':line.startsWith('@@')?'hunk':'';
    pre.append(draw('span',cls,line+'\n'));
  }
  return pre;
}
function stepCard(turn,step){
  const kinds={list:'列出目录',read:'读取文件',edit:'修改文件',create:'新建文件',command:'运行命令',diff:'读取 Git Diff'};
  const states={pending:'待审批',approved:'已批准',executing:'执行中',cancelled:'已取消',denied:'已拒绝',done:'已完成',error:'未通过',interrupted:'已中止'};
  const pending=step.state==='pending',box=draw('details','op '+step.state);
  const head=draw('summary');
  const destination=step.kind==='command'?step.argv.join(' '):step.path||(step.kind==='list'?'.':'');
  head.append(draw('strong','',kinds[step.kind]),draw('code','',destination),draw('span','',states[step.state]));
  box.append(head);
  box.open=pending||step.state==='error';
  if(step.message)box.append(draw('p','purpose',step.message));
  if(step.kind==='read')box.append(draw('p','stamp','从第 '+step.start+' 行开始，最多 250 行'));
  if(step.kind==='command'){
    box.append(draw('pre','log',JSON.stringify(step.argv)),draw('p','warning','命令可能运行项目脚本，并改变文件。不同系统的权限限制不同，只批准你信任的命令。'));
  }
  if(step.preview)box.append(diffView(step.preview));
  if(step.result.code!=null)box.append(draw('p','stamp','退出码 '+step.result.code));
  if(step.result.output){
    box.append(step.kind==='diff'?diffView(step.result.output):draw('pre','log',step.result.output));
  }
  if(step.result.truncated)box.append(draw('p','stamp','仅显示部分内容，共 '+step.result.total+' 行。'));
  if(pending){
    const chatId=ui.chat.id;
    box.append(draw('p','stamp','批准后将执行一次，结果发给 '+names[turn.source]+' · '+turn.model+'。15 分钟内有效。'));
    const actions=draw('footer','row');
    const decide=allow=>guard(async()=>{
      const buttons=actions.querySelectorAll('button');
      buttons.forEach(b=>b.disabled=true);
      try{await ask({op:'decision',turn:turn.id,step:step.id,allow});}
      finally{
        if(ui.chat?.id===chatId)await openChat(chatId,true);
        buttons.forEach(b=>b.disabled=false);
      }
    });
    actions.append(button('拒绝并停止',decide(false),'button'),button('批准一次',decide(true),'button primary'));
    box.append(actions);
  }
  return box;
}
