'use strict';
const $=id=>document.getElementById(id);
const names={codex:'Codex',antigravity:'Antigravity',web:'网页对话'};
const states={queued:'等待中',running:'整理中',done:'已完成',failed:'失败',cancelled:'已取消',skipped:'已跳过'};
const types={add:'新增',merge:'合并',replace:'替换',conflict:'冲突',duplicate:'重复'};
const tabs={review:'候选与冲突',summary:'会话摘要',knowledge:'项目知识',tasks:'整理任务',history:'处理记录',settings:'设置'};
const outcomes={accepted:'已采用',rejected:'已忽略',duplicate:'已去重'};
const selected=new Set();
let tab='review',data,notes=[],toastTimer,limit=40;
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
function render(){
  const c=data.settings, running=data.jobs.filter(r=>['queued','running'].includes(r.status)).length;
  const metrics=[['后台模式',!data.learn?'提炼已关闭':c.paused?'已暂停':c.auto?'新会话自动':'手动'],['今日后台调用',data.used+' / '+c.limit],['待审核',data.pending.length+' 条'],['进行中与排队',running+' 项']];
  $('metrics').replaceChildren(...metrics.map(([title,value])=>{const d=el('div');d.append(el('small',title),el('strong',value));return d;}));
  $('notices').replaceChildren();
  for(const [source,error] of Object.entries(data.blocks)){
    const d=el('div',names[source]+' 已暂停 · '+error,'notice');
    d.append(btn('已处理，恢复队列',()=>change({op:'resume',source},'队列已恢复，失败任务可单独重试')));
    $('notices').append(d);
  }
  if(!data.learn)$('notices').append(el('p','请先在首页左下角「自动记忆」中打开长期记忆提炼。','notice'));
  if(data.external)$('notices').append(el('p','容器模式 · 后台任务需要在宿主机运行 python host_worker.py。','notice'));
  $('tabs').replaceChildren(...Object.entries(tabs).map(([k,v])=>{const b=btn(v,()=>switchTo(k));b.setAttribute('aria-pressed',String(k===tab));return b;}));
  $('filters').hidden=tab==='settings';
  $('source').hidden=tab==='knowledge';
  $('status').hidden=!['tasks','review','history'].includes(tab);
  choices('status',{'':'全部状态',...(tab==='history'?outcomes:tab==='review'?types:{...states,none:'未处理'})});
  $('actions').replaceChildren();$('content').replaceChildren();
  if(tab==='settings')return settings();
  const q=$('q').value.trim().toLowerCase(),project=$('project').value,src=$('source').value;
  if(tab==='history')$('actions').append(el('small','最近 100 条已处理的建议，按提出时间排列。'));
  const pool=tab==='review'?data.pending:tab==='history'?data.history:tab==='knowledge'?notes:data.jobs;
  const rows=pool.filter(x=> (!project||project===(x.project||'∅')) &&
    (tab==='knowledge'||!src||src===x.source) && (tab!=='summary'||x.summary) &&
    ($('status').hidden||!$('status').value||$('status').value===(tab==='history'?x.state:x.action||x.status||'none')) &&
    (!q||[x.title,x.subject,x.body,x.summary,x.old].join(' ').toLowerCase().includes(q)));
  if(tab==='tasks'){
    $('actions').append(el('small','仅已共享的会话。旧会话需要手动勾选，长对话会分批计数。'));
    const b=btn('整理所选（'+selected.size+'）',async()=>{
      if(await confirmAction('提交 '+selected.size+' 条会话？','仅发送给各自来源的模型，会消耗登录账号的额度。已完成的部分不会重复处理。')){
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
      if(tab==='knowledge')foot.append(el('small',r.shared?'允许共享 · 同时受来源开关控制':'仅本机可见'));
      if(r.thread_id||tab==='summary')foot.append(origin(r.thread_id||r.id));
    }
    card.append(foot);$('content').append(card);
  }
  if(rows.length>limit)$('content').append(btn('更多记录',()=>{limit+=40;render();}));
}
function settings(){
  const cfg={...data.settings},form=el('article');
  form.append(el('h2','模型与隐私'),el('p','各客户端只整理自己的会话。登录失败或额度不足时暂停该来源，不会自动切换供应商。'));
  for(const [k,name] of Object.entries(names).filter(([key])=>key!=='web')){
    form.append(el('p',name+'　'+(data.external?'宿主机执行':data.cli[k]?'已检测到命令行程序，实际运行时检查登录':'未找到命令行程序'),'quote'));
  }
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
  const projects=new Set([...data.jobs,...notes].map(x=>x.project||'∅'));
  choices('project',{'':'全部项目',...Object.fromEntries([...projects].map(p=>[p,p==='∅'?'未归类':p]))});render();
}
for(const k of ['q','project','source','status'])$(k).oninput=()=>{selected.clear();limit=40;render();};
$('refresh').onclick=()=>load().catch(e=>toast(e.message));
setInterval(()=>{
  if(!document.hidden&&tab==='tasks'&&!selected.size&&!$('confirm').open)load(true).catch(e=>toast(e.message));
},15000);
load().catch(e=>toast(e.message));
