'use strict';
const $=id=>document.getElementById(id);
const names={codex:'Codex',antigravity:'Antigravity',web:'网页对话'};
const states={queued:'等待中',running:'整理中',done:'已完成',failed:'失败',cancelled:'已取消',skipped:'已跳过'};
const types={add:'新增',merge:'合并',replace:'替换',conflict:'冲突',duplicate:'重复'};
const tabs={progress:'项目进度',review:'候选与冲突',summary:'会话摘要',knowledge:'项目知识',tasks:'整理任务',history:'处理记录',settings:'设置'};
const outcomes={accepted:'已采用',rejected:'已忽略',duplicate:'已去重'};
const selected=new Set();
let tab=location.hash==='#progress'?'progress':'review',data,notes=[],toastTimer,limit=40;
function el(tag,text='',cls=''){
  const e=document.createElement(tag);e.className=cls;e.textContent=text;return e;
}
function btn(label,run,cls=''){
  const b=el('button',label,cls);
  b.onclick=async()=>{b.disabled=true;try{await run();}catch(e){toast(e.message);}finally{b.disabled=false;}};
  return b;
}
function toast(message){
  $('feedback').textContent=message;$('feedback').hidden=false;
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('feedback').hidden=true,4600);
}
async function api(path,body){
  const r=await fetch('/api/'+path,body?{method:'POST',headers:{'X-Requested-With':'local-memory','Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'});
  const value=await r.json();if(!r.ok)throw new Error(value.error||'操作失败');return value;
}
function confirmAction(title,detail){
  const d=$('confirm');$('confirm-title').textContent=title;$('confirm-text').textContent=detail;
  d.returnValue='cancel';d.showModal();return new Promise(resolve=>{d.onclose=()=>resolve(d.returnValue==='ok');});
}
async function change(body,text){
  await api('ai',body);selected.clear();await load();toast(text);
}
function choices(id,values){
  const box=$(id),before=box.value;
  box.replaceChildren(...Object.entries(values).map(([k,v])=>new Option(v,k)));
  if(Object.hasOwn(values,before))box.value=before;
}
function date(x){return x?new Date(x*1000).toLocaleString('zh-CN',{hour12:false}):'';}
function origin(id,title='查看原文'){
  const a=el('a',title);a.href='/?thread='+encodeURIComponent(id);return a;
}
function switchTo(next){
  tab=next;selected.clear();limit=40;$('q').value='';$('status').value='';
  render();
}
const layerNames=['项目','全局','技术知识','决策','进展','临时','待办'];
const life={active:'有效',doing:'进行中',done:'已完成',expired:'已过期',archived:'已归档'};
function pick(label,values,current){
  const select=el('select');select.setAttribute('aria-label',label);
  for(const [v,text] of Object.entries(values))select.add(new Option(text,v));
  select.value=current;return select;
}
function updateLife(row,values){
  return change({op:'lifecycle',id:row.id,...values},'已更新记忆状态');
}
function memoryTools(r,foot){
  if(['expired','archived'].includes(r.state)){
    foot.append(btn('恢复',()=>updateLife(r,{state:'active',days:r.layer==='临时'?7:0})));
    return;
  }
  if(r.layer==='待办'){
    if(r.state==='active')foot.append(btn('开始',()=>updateLife(r,{state:'doing'})));
    if(r.state!=='done')foot.append(btn('完成',()=>updateLife(r,{state:'done'}),'primary'));
    if(r.state!=='active')foot.append(btn('重开',()=>updateLife(r,{state:'active'})));
  }
  foot.append(btn('归档',()=>updateLife(r,{state:'archived'})));
}
function profile(r,card,meta,foot){
  meta.prepend(el('span',r.layer,'pill'),el('span',life[r.state],'pill'));
  const row=el('div','','row');
  const layer=pick('记忆分类',Object.fromEntries(layerNames.map(n=>[n,n])),r.layer);
  const expiry=pick('有效期',{'':'保持有效期',0:'长期',1:'1 天',7:'7 天',30:'30 天',90:'90 天'},'');
  layer.onchange=()=>{expiry.value=layer.value==='临时'?'7':layer.value!==r.layer?'0':'';};
  row.append(layer,expiry,btn('保存分类',async()=>{
    if(layer.value==='全局'&&r.layer!=='全局'&&!await confirmAction('设为全局记忆？','开启共享与跨项目匹配后，其他项目可检索到此内容。'))return;
    const attrs={layer:layer.value};
    if(layer.value!=='待办'&&['doing','done'].includes(r.state))attrs.state='active';
    if(expiry.value!=='')attrs.days=Number(expiry.value);
    await updateLife(r,attrs);
  }));
  if(r.expires)row.append(el('small',date(r.expires)+' 到期'));
  card.append(row);
  memoryTools(r,foot);
}
let progressVersion=0;
async function progress(q){
  const version=++progressVersion,box=$('project');
  if(!box.value)box.selectedIndex=Math.min(1,box.options.length-1);
  const path=box.value==='∅'?'':box.value;
  const title=el('article','','checkpoint');
  title.append(el('h2',path||'未归类'),el('p','按已共享的记忆和会话摘要汇总。只显示当前项目，每组展示最近 12 条，摘要最多 6 条。'));
  const form=el('form'),text=el('input');
  text.placeholder='添加一条项目待办';text.maxLength=500;text.required=true;
  const add=el('button','添加待办','primary');
  form.append(text,add);form.onsubmit=async e=>{
    e.preventDefault();if(!text.value.trim())return;
    add.disabled=true;
    try{
      await api('memory',{body:text.value,title:text.value.trim().slice(0,64),layer:'待办',project:path,shared:true});
      await load();toast('已添加共享待办');
    }catch(err){toast(err.message);}finally{add.disabled=false;}
  };
  title.append(form,el('small','新待办会共享给客户端，可在记忆库修改。'));
  $('content').append(title);
  const groups=await api('progress?project='+encodeURIComponent(path));
  if(tab!=='progress'||version!==progressVersion)return;
  const board=el('div','','board');
  for(const [key,label] of Object.entries({doing:'进行中',pending:'待办',completed:'已完成',milestones:'阶段进展',decisions:'当前决策',summaries:'最近摘要'})){
    const section=el('article'),rows=groups[key].filter(r=>[r.title,r.body,r.summary].join(' ').toLowerCase().includes(q));
    section.append(el('h2',label+' · '+rows.length));
    if(!rows.length)section.append(el('p','暂无记录'));
    for(const r of rows){
      const item=el('div','','entry'),foot=el('footer');
      item.append(el('small',date(r.stamp)),el('h3',r.title));
      if(r.title!==(r.summary||r.body))item.append(el('p',r.summary||r.body));
      if(r.thread_id||key==='summaries')foot.append(origin(r.thread_id||r.id));
      if(r.layer==='待办')memoryTools(r,foot);
      item.append(foot);section.append(item);
    }
    board.append(section);
  }
  $('content').append(board);
}

function render(){
  const c=data.settings, running=data.jobs.filter(r=>['queued','running'].includes(r.status)).length;
  const metrics=[['后台模式',!data.learn?'提炼已关闭':c.paused?'已暂停':c.auto?'新会话自动':'手动'],['今日后台调用',data.used+' / '+c.limit],['待审核',data.pending.length+' 条'],['进行中与排队',running+' 项']];
  $('metrics').replaceChildren(...metrics.map(([title,value])=>{const d=el('div');d.append(el('small',title),el('strong',value));return d;}));
  $('notices').replaceChildren();
  $('metrics').firstChild.append(el('small',c.organizer==='antigravity'?'Antigravity · '+(c.model||'默认模型'):'各自来源'));
  for(const [source,error] of Object.entries(data.blocks)){
    const d=el('div',names[source]+' 已暂停 · '+error,'notice');
    d.append(btn('已处理，恢复队列',()=>change({op:'resume',source},'队列已恢复，失败任务可单独重试')));
    $('notices').append(d);
  }
  if(!data.learn)$('notices').append(el('p','请先在首页左下角「自动记忆」中打开长期记忆提炼。','notice'));
  if(data.external)$('notices').append(el('p','容器模式 · 后台任务需要在宿主机运行 python host_worker.py。','notice'));
  $('tabs').replaceChildren(...Object.entries(tabs).map(([k,v])=>{const b=btn(v,()=>switchTo(k));b.setAttribute('aria-pressed',String(k===tab));return b;}));
  $('filters').hidden=tab==='settings';
  $('source').hidden=['knowledge','progress'].includes(tab);
  $('layer').hidden=tab!=='knowledge';
  choices('layer',{'':'全部分类',...Object.fromEntries(layerNames.map(name=>[name,name]))});
  $('status').hidden=!['tasks','review','history','knowledge'].includes(tab);
  choices('status',{'':'全部状态',...(tab==='knowledge'?life:tab==='history'?outcomes:tab==='review'?types:{...states,none:'未处理'})});
  $('actions').replaceChildren();$('content').replaceChildren();
  if(tab==='settings')return settings();
  const q=$('q').value.trim().toLowerCase(),project=$('project').value,src=$('source').value;
  if(tab==='progress')return progress(q).catch(e=>toast(e.message));
  if(tab==='knowledge')$('actions').append(el('small','临时记忆默认 7 天。归档、过期与已完成的记录会保留原文，并退出常规检索。'));
  if(tab==='history')$('actions').append(el('small','最近 100 条已处理的建议，按提出时间排列。'));
  const pool=tab==='review'?data.pending:tab==='history'?data.history:tab==='knowledge'?notes:data.jobs;
  const rows=pool.filter(x=> (!project||project===(x.project||'∅')) &&
    ($('layer').hidden||!$('layer').value||$('layer').value===x.layer) && (tab==='knowledge'||!src||src===x.source) && (tab!=='summary'||x.summary) &&
    ($('status').hidden||!$('status').value||$('status').value===(['knowledge','history'].includes(tab)?x.state:x.action||x.status||'none')) &&
    (!q||[x.title,x.subject,x.body,x.summary,x.old].join(' ').toLowerCase().includes(q)));
  if(tab==='tasks'){
    $('actions').append(el('small','仅已共享的会话。旧会话需要手动勾选，长对话会分批计数。'));
    const b=btn('整理所选（'+selected.size+'）',async()=>{
      if(await confirmAction('提交 '+selected.size+' 条会话？',(c.organizer==='antigravity'?'所选的共享片段将统一发给 Antigravity。':'所选的共享片段发给各自来源的模型。')+'会消耗登录账号的额度，已完成部分不会重复处理。')){
        await change({op:'queue',ids:[...selected]},'已加入队列');
      }
    },'primary');
    b.disabled=!selected.size||!data.learn;$('actions').append(b);
  }
  if(!rows.length){
    const d=el('article');d.append(el('h2',tab==='review'?'暂无待审核内容':'暂无匹配记录'));
    d.append(el('p',tab==='review'?'模型提出的合并、变更和不确定结论会出现在这里。':'可调整筛选条件，或选择会话进行整理。'));
    if(tab!=='tasks')d.append(btn('查看整理任务',()=>switchTo('tasks')));
    $('content').append(d);return;
  }
  for(const r of rows.slice(0,limit)){
    const card=el('article'),meta=el('div','','row'),foot=el('footer');
    if(r.source)meta.append(el('span',names[r.source],'pill'));
    if(tab==='tasks'){
      const check=el('input');check.type='checkbox';check.checked=selected.has(r.id);
      check.disabled=['queued','running'].includes(r.status)||r.cursor>=r.count;
      check.setAttribute('aria-label','选择会话 '+r.title);
      check.onchange=()=>{if(check.checked&&selected.size>=100){check.checked=false;toast('一次最多选择 100 条');return;}
        check.checked?selected.add(r.id):selected.delete(r.id);render();};
      meta.prepend(check);meta.append(el('span',states[r.status]||'未处理',r.status==='failed'?'pill warn':'pill'));
    }
    if(tab==='history')meta.append(el('span',outcomes[r.state],'pill'));
    if(tab==='review'||tab==='history')meta.append(el('span',types[r.action],'pill'+(r.action==='conflict'?' warn':'')),el('span',r.origin==='live'?'对话内':'后台','muted'));
    meta.append(el('small',date(r.stamp||r.summarized||r.updated)));
    card.append(meta,el('h3',r.subject?r.kind+' · '+r.subject:r.title),el('small',r.project||'未归类'));
    if(tab==='history'){
      card.append(el('p',r.body,'quote'),el('p',r.reason),el('small','来源 · '+r.title+' · 第 '+(r.seq+1)+' 条消息'));
      foot.append(origin(r.tid));
    }else if(tab==='review'){
      if(r.old)card.append(el('p','原记忆　'+r.old,'quote'));
      card.append(el('p','建议　'+r.body,'quote'),el('p',r.reason),el('small','来源 · '+r.title+' · 第 '+(r.seq+1)+' 条消息'));
      foot.append(origin(r.tid),btn('忽略',()=>change({op:'reject',id:r.id},'已忽略')));
      if(r.target&&r.locked!==0)foot.append(el('small','原记忆由用户管理，不可覆盖'));
      else foot.append(btn(r.target?'采用新版本':'加入记忆库',async()=>{
        if(!r.target||await confirmAction('采用这个版本？','旧版本将保留，可以在记忆库中恢复。'))await change({op:'accept',id:r.id},'记忆已保存');
      },'primary'));
    }else if(tab==='tasks'){
      card.append(el('p',(r.eligible?'升级后会话':'仅手动')+' · 已处理 '+r.cursor+' / '+r.count+' 条消息'));
      if(r.error)card.append(el('p',r.error,'notice'));
      foot.append(origin(r.id));
      if(['running','queued'].includes(r.status))foot.append(btn('取消任务',()=>change({op:'cancel',id:r.id},'已取消，已经发送的请求无法撤回')));
      if(['failed','cancelled','skipped'].includes(r.status)&&r.cursor<r.count)
        foot.append(btn('重试',()=>change({op:'queue',ids:[r.id]},'已重新排队')));
    }else{
      card.append(el('p',r.summary||r.body,'quote'));
      if(tab==='knowledge')profile(r,card,meta,foot);
      if(tab==='knowledge')foot.append(el('small',r.shared?'允许共享 · 同时受来源开关控制':'仅本机可见'));
      if(r.thread_id||tab==='summary')foot.append(origin(r.thread_id||r.id));
    }
    card.append(foot);$('content').append(card);
  }
  if(rows.length>limit)$('content').append(btn('更多记录',()=>{limit+=40;render();}));
}
function settings(){
  const cfg={...data.settings},form=el('article');
  form.append(el('h2','模型与隐私'),el('p','统一整理时，Codex、Antigravity 和网页对话的共享片段将发给 Antigravity。聊天模型和登录配置不变。登录、额度或调用失败时暂停该端，不自动切换。'));
  for(const [k,name] of Object.entries(names).filter(([key])=>key!=='web')){
    form.append(el('p',name+'　'+(data.external?'宿主机执行':data.cli[k]?'已检测到命令行程序，实际运行时检查登录':'未找到命令行程序'),'quote'));
  }
  const route=pick('后台整理方式',{antigravity:'Antigravity 统一整理',original:'按原客户端分别整理'},cfg.organizer);
  const model=el('input');model.type='text';model.value=cfg.model;model.maxLength=97;model.placeholder='留空使用 CLI 默认模型';
  const provider=el('label','后台整理'),variant=el('label','Gemini 模型');
  provider.append(route);variant.append(model);
  route.onchange=()=>{cfg.organizer=route.value;variant.hidden=route.value==='original';};
  route.onchange();model.oninput=()=>{cfg.model=model.value.trim();};
  form.append(provider,variant,el('small','可填写 agy models 列出的 Gemini 型号。整理方式只影响之后领取的批次。'));
  function field(k,label,type='checkbox',max=100){
    const l=el('label'),input=el('input');input.type=type;
    if(type==='checkbox')input.checked=cfg[k];else{input.value=cfg[k];input.min=1;input.max=max;}
    input.oninput=()=>cfg[k]=type==='checkbox'?input.checked:Number(input.value);
    l.append(input,label);form.append(l);
  }
  field('live','对话内提炼 · 允许新会话通过 MCP 提交候选和摘要');
  field('auto','只自动整理新会话 · 旧会话续聊仍需手动选择');
  field('merge','允许自动合并能逐字核实的补充内容');
  field('paused','暂停后台队列（已发送的请求无法撤回）');
  field('idle','会话空闲时间（分钟）','number',1440);
  field('limit','每日后台调用上限（包含重试）','number');
  form.append(el('p','提交的共享片段会发送给对应服务商，并消耗现有账号额度。原文无法核实的推断和冲突需要在网页审核。'));
  const f=el('footer');f.append(btn('保存设置',()=>change({op:'settings',values:cfg},'设置已保存'),'primary'));form.append(f);$('content').append(form);
}
async function load(background=false){
  const [dashboard,library]=await Promise.all([api('ai'),api('memories')]);
  if(background&&(tab!=='tasks'||selected.size||$('confirm').open))return;
  data=dashboard;notes=library.items;
  const projects=new Set([...notes,...data.jobs].map(x=>x.project||'∅'));projects.add('∅');
  choices('project',{'':'全部项目',...Object.fromEntries([...projects].map(p=>[p,p==='∅'?'未归类':p]))});render();
}
for(const k of ['q','project','source','status','layer'])$(k).oninput=()=>{selected.clear();limit=40;render();};
$('refresh').onclick=()=>load().catch(e=>toast(e.message));
setInterval(()=>{
  if(!document.hidden&&tab==='tasks'&&!selected.size&&!$('confirm').open)load(true).catch(e=>toast(e.message));
},15000);
load().catch(e=>toast(e.message));
