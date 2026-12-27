'use strict';
const views = {all:'全部对话', favorites:'我的收藏', memories:'记忆库'};
const list = $('list'), header = $('detail-head'), reader = $('messages'), dialog = $('dialog'), search = $('search');
const state = {view:'all', source:null, project:null, q:'', items:[], active:null, stats:null};
const isMemory = () => state.view === 'memories';
function openReader(show) { document.body.classList.toggle('reading', show); }
function openNav(show) { document.body.classList.toggle('navigating', show); }
$('open-nav').onclick = () => openNav(true);
$('scrim').onclick = $('close-nav').onclick = () => openNav(false);
function resetView(view='all') {
  clearTimeout(delay);
  Object.assign(state, {view, q:'', project:null, source:null});
  search.value = '';
}
function change(fn) {
  fn();
  openNav(false);
  openReader(false);
  renderNav();
  refresh();
}
function navItem(label, glyph, n, selected, onClick) {
  const e = button(label, () => change(onClick), 'nav-item', glyph);
  e.title = label;
  e.setAttribute('aria-pressed', String(selected));
  if (n != null) e.append(draw('small','',n));
  return e;
}
function renderNav() {
  const s = state.stats;
  if (!s) return;
  $('views').replaceChildren(...Object.entries(views).map(([key,label],i) =>
    navItem(label, ['chats','star','book'][i], [s.count,s.favorites,s.memories][i], state.view===key, () => resetView(key))));
  $('sources').replaceChildren(...s.sources.filter(o=>names[o.source]).map(({source,count}) =>
    navItem(names[source], source, count, state.source===source, () => {
      if (isMemory()) state.view='all';
      state.source = state.source===source ? null : source;
    })));
  renderProjects();
  $('sync').disabled = s.syncing;
  $('sync-label').textContent = s.syncing ? '正在同步…' : '同步对话';
  const status = $('sync-status');
  status.classList.toggle('issue', !!s.errors.length);
  status.replaceChildren(draw('i'),draw('span','',s.errors.length ? '查看同步问题' : s.synced_at ? '自动记忆 · 同步于 '+time(s.synced_at) : '等待首次同步'),icon('info'));
}
function renderProjects() {
  const query = $('project-query').value.toLowerCase();
  const items = state.stats.projects.filter(p => (p.project || '未归类').toLowerCase().includes(query));
  $('projects').replaceChildren(...items.map(({project,count}) => {
    const e = navItem(projectName(project),'folder',isMemory()? null : count,state.project===project,() => {
      state.project=state.project===project ? null : project;
    });
    e.title = project || '未归类';
    return e;
  }));
  if (!items.length) $('projects').append(draw('p','hint',query ? '未找到项目' : '暂无项目'));
}
$('find-project').onclick = () => {
  const field = $('project-query');
  field.hidden = !field.hidden;
  if (field.hidden) { field.value=''; renderProjects(); }
  else field.focus();
};
$('project-query').oninput = renderProjects;
let poll;
async function loadStatus() {
  const previous = state.stats;
  const data = await api('status');
  state.stats = data;
  renderNav();
  clearTimeout(poll);
  if (data.syncing) poll = setTimeout(() => loadStatus().catch(e=>toast(e.message)), 1600);
  if (previous?.syncing && !data.syncing) {
    toast(data.errors.length ? '同步结束，部分来源存在问题' : '同步完成');
    refresh(state.active,true);
  }
}
$('sync').onclick = async () => {
  $('sync').disabled = true;
  try {
    await api('sync',{});
    state.stats.syncing = true;
    await loadStatus();
  } catch(e) { toast(e.message); $('sync').disabled=false; }
};
function renderSearch() {
  $('list-title').textContent = views[state.view];
  search.placeholder = isMemory() ? '搜索记忆' : '搜索标题或对话内容';
  search.setAttribute('aria-label',search.placeholder);
  $('clear').hidden = !search.value;
  $('shortcut').hidden = !!search.value;
  $('filters').replaceChildren();
  for (const key of ['source','project']) {
    if (state[key] == null) continue;
    const label = key==='project' ? projectName(state.project) : names[state.source];
    const chip = button(label,() => change(() => state[key]=null),'chip');
    chip.title = '移除筛选 · ' + (state[key] || label);
    chip.append(icon('close'));
    $('filters').append(chip);
  }
}
let listToken=0, detailToken=0;
function appendItems(items,total) {
  for (const item of items) {
    const el = draw('button','entry');
    el.dataset.id=item.id;
    const row = draw('div','row meta');
    row.append(icon(item.source || 'book'),draw('span','',names[item.source] || projectName(item.project)));
    if (item.revision) row.append(draw('small','auto-tag',item.locked?'手动':'自动 · v'+item.revision));
    if (item.favorite) row.append(icon('star'));
    row.append(draw('time','',time(item.updated)));
    const title = draw('strong'), desc = draw('div','summary');
    highlighted(title,item.title || '未命名');
    const preview = item.snippet || item.body || '';
    const matchAt = state.q ? preview.toLowerCase().indexOf(state.q.toLowerCase()) : 0;
    const start = Math.max(0, matchAt - 20);
    const raw = (start ? '…' : '') + preview.slice(start,start+500).replace(/\s+/g,' ').trim();
    highlighted(desc,raw || projectName(item.project));
    el.title = item.title;
    el.append(row,title,desc);
    el.onclick=() => { openReader(true); show(item); };
    list.append(el);
  }
  if (!isMemory() && state.items.length<total && items.length) {
    const more = button('加载更多',async () => {
      more.disabled=true;
      const token=listToken;
      try {
        const data=await getItems(state.items.length);
        if (token!==listToken) return;
        more.remove();
        state.items.push(...data.items);
        appendItems(data.items,data.total);
      } catch(e) { toast(e.message); more.disabled=false; }
    },'load');
    list.append(more);
  }
  setActive(state.active);
}
function setActive(id) {
  state.active=id;
  for (const el of list.querySelectorAll('.entry')) el.setAttribute('aria-current',String(el.dataset.id===String(id)));
}
function getItems(offset=0) {
  const params=new URLSearchParams();
  if(state.project!==null) params.set('project',state.project);
  if(state.q) params.set('q',state.q);
  if (!isMemory()) {
    params.set('offset',offset);
    params.set('limit',50);
    if (state.source) params.set('source',state.source);
    if (state.view==='favorites') params.set('favorite','1');
  }
  return api((isMemory()?'memories?':'threads?')+params);
}
function empty(el,text,detail='') {
  const block=draw('div','empty');
  block.append(icon(detail ? 'info' : 'search'),draw('strong','',text));
  if (detail) block.append(draw('p','',detail));
  el.replaceChildren(block);
}
async function refresh(id=null,keepPosition=false) {
  const token=++listToken;
  const detail=++detailToken;
  if (id && !keepPosition && !isMemory()) loadingThread({id});
  renderSearch();
  try {
    const data=await getItems();
    if (token!==listToken) return;
    $('count').textContent=data.total;
    state.items=data.items;
    list.replaceChildren();
    appendItems(data.items,data.total);
    if (!data.items.length) empty(list,state.q ? '没有匹配结果' : isMemory() ? '还没有记忆' : '没有对话');
    if (detail!==detailToken) return setActive(state.active);
    const item=state.items.find(x=>x.id===id) || (id && !isMemory() ? {id} : state.items[0]);
    if (item) {
      // On phones the list occupies the entire screen until a row is opened.
      if (!id && !isMemory() && !reader.getClientRects().length) {
        setActive(null);
        updateURL(null);
        messagePage=null;
        reader.onscroll=null;
        header.replaceChildren();
        reader.replaceChildren();
        return;
      }
      await show(item,keepPosition);
    } else {
      setActive(null);
      header.replaceChildren();
      updateURL(null);
      empty(reader,isMemory() ? '保存值得记住的内容' : '暂无可读对话',isMemory() ? '新建一条记忆，或在对话中将消息存为记忆。' : state.q || state.project!==null || state.source || state.view==='favorites' ? '试试其他关键词或筛选条件。' : '在左侧点击「同步对话」，导入本地记录。');
      if (isMemory()) reader.firstChild.append(button('新建记忆',()=>editMemory(),'button primary','plus'));
      openReader(false);
    }
  } catch(e) {
    if (token===listToken && detail===detailToken) {empty(list,'获取列表失败',e.message); header.replaceChildren(); reader.replaceChildren();}
  }
}
matchMedia('(max-width:745px)').addEventListener('change',e=>{
  if (!e.matches && !state.active && state.items.length) show(state.items[0]);
});
function updateURL(id) {
  const url=new URL(location.href);
  if (id && !isMemory()) url.searchParams.set('thread',id);
  else url.searchParams.delete('thread');
  history.replaceState(null,'',url);
}
let delay;
function query() {
  clearTimeout(delay);
  change(()=>state.q=search.value.trim());
}
search.oninput = e => {
  renderSearch();
  clearTimeout(delay);
  if (!e.isComposing) delay=setTimeout(query,240);
};
search.oncompositionend=()=>{ clearTimeout(delay); delay=setTimeout(query,240); };
search.onkeydown=e=>{if (e.key==='Enter' && !e.isComposing) query();};
$('clear').onclick=()=>{search.value=''; query(); search.focus();};
document.addEventListener('keydown',e=>{
  if (dialog.open || e.isComposing) return;
  if (e.key==='Escape') {openNav(false); openReader(false);}
  if (e.key==='/' && e.target.tagName!=='INPUT') {
    e.preventDefault(); openReader(false); openNav(false); search.focus(); search.select();
  }
});
function messageCard(item,message) {
  const self=message.role==='user';
  const card=draw('article',self?'self':'agent');
  const body=prose(message.text);
  const bar=draw('header','row');
  const avatar=draw('div','avatar '+(self?'person':item.source));
  avatar.append(icon(self?'user':item.source));
  bar.append(avatar,draw('strong','',self?'我':names[item.source]),draw('time','',time(message.ts,true)));
  const save=button('存为记忆',()=>{
    const selection=window.getSelection();
    const snippet=selection && body.contains(selection.anchorNode) && body.contains(selection.focusNode) && selection.toString().trim();
    editMemory({body:snippet || message.text,project:item.project,thread_id:item.id,shared:item.shared});
  },'icon-button','save');
  save.onmousedown=e=>e.preventDefault();
  bar.append(button('复制消息',()=>copyText(message.text),'icon-button','copy'),save);
  card.append(bar,body);
  return card;
}
const pageSize=10;
let messagePage=null;
function getPage(id,params={}) {
  return api('thread?'+new URLSearchParams({id,limit:pageSize,...params}));
}
function loadingThread(row) {
  messagePage=null;
  reader.onscroll=null;
  const controls=draw('div','row controls');
  controls.append(button('返回列表',()=>openReader(false),'icon-button back','back'));
  header.replaceChildren(controls);
  if (row.title) header.append(draw('h2','',row.title));
  const status=draw('div','empty','正在加载对话…');
  status.setAttribute('role','status');
  reader.replaceChildren(status);
}
function renderMessages({thread:item,messages,matches}) {
  const page=messagePage={item,query:state.q};
  let first,end,cursor=0,busy=false,previousTop=0;
  const earlier=button('加载更早的消息',()=>extend(true),'load','up');
  const later=button('加载后续消息',()=>extend(false),'load','down');
  const label=draw('span');
  const matchesBar=draw('div','row matches');
  if (matches.length) {
    matchesBar.append(label,button('上一个匹配',()=>jump(-1),'icon-button','up'),button('下一个匹配',()=>jump(1),'icon-button','down'));
  }
  function updateHeader() {
    detailBar(item);
    if (matches.length) header.append(matchesBar);
    earlier.hidden=first===0;
    later.hidden=end>=item.count;
  }
  function focusMatch() {
    label.textContent='匹配消息 '+(cursor+1)+' / '+matches.length;
    const card=reader.querySelectorAll('article')[matches[cursor]-first];
    (card?.querySelector('mark') || card)?.scrollIntoView({block:'center'});
  }
  function render(rows) {
    first=rows[0]?.seq ?? 0;
    end=first+rows.length;
    reader.replaceChildren(earlier,...rows.map(m=>messageCard(item,m)),later);
    updateHeader();
    if (matches.length) focusMatch();
    else reader.scrollTop=reader.scrollHeight;
    previousTop=reader.scrollTop;
  }
  async function fetchRows(params,apply) {
    if (busy) return;
    busy=true;
    earlier.disabled=later.disabled=true;
    try {
      const data=await getPage(item.id,params);
      if (page!==messagePage) return;
      if (data.messages.length===0) throw new Error('对话已更新，请重新打开');
      item.count=data.thread.count;
      apply(data.messages);
    } catch(e) {
      if (page===messagePage) toast(e.message);
    } finally {
      earlier.disabled=later.disabled=busy=false;
    }
  }
  function extend(up) {
    const control=up?earlier:later;
    if (control.hidden || busy) return;
    control.querySelector('span').textContent='加载中…';
    fetchRows(up?{before:first}:{offset:end},rows=>{
      const cards=rows.map(m=>messageCard(item,m));
      if (up) {
        // Preserve the visible message even when the first page hides the button.
        const anchor=earlier.nextElementSibling;
        const top=anchor.getBoundingClientRect().top;
        earlier.after(...cards);
        first=rows[0].seq;
        earlier.hidden=first===0;
        reader.scrollTop+=anchor.getBoundingClientRect().top-top;
        previousTop=reader.scrollTop;
      } else {
        later.before(...cards);
        end+=rows.length;
        later.hidden=end>=item.count;
      }
    }).finally(()=>control.querySelector('span').textContent=up?'加载更早的消息':'加载后续消息');
  }
  function jump(delta) {
    if (busy) return;
    const next=(cursor+delta+matches.length)%matches.length;
    const seq=matches[next];
    if (seq>=first && seq<end) {
      cursor=next;
      focusMatch();
      previousTop=reader.scrollTop;
      return;
    }
    const offset=Math.max(0,Math.min(seq-Math.floor(pageSize/2),item.count-pageSize));
    fetchRows({offset},rows=>{cursor=next; render(rows);});
  }
  // Don't discard earlier pages while reading or navigating search results.
  page.preserve=()=>busy || matches.length>0 || !later.hidden ||
    reader.scrollHeight-reader.clientHeight-reader.scrollTop>2;
  page.update=row=>{
    if (row.count!=null) Object.assign(item,row);
    updateHeader();
  };
  render(messages);
  reader.onscroll=()=>{
    const top=reader.scrollTop;
    if (top<previousTop && top<=80) extend(true);
    else if (top>previousTop && reader.scrollHeight-reader.clientHeight-top<=80) extend(false);
    previousTop=top;
  };
}
function modify(item, patch) {
  return isMemory()? api('memory',{id:item.id,share_only:true,...patch}) : api('thread',{id:item.id,...patch});
}
const sharingInfo='开启后，Codex 和 Antigravity 可通过 MCP 检索此条内容，包括已启用的跨项目自动匹配和手动搜索。关闭后仅在 ai-memory 网页中可见。';
function detailBar(item) {
  const controls=draw('div','row controls');
  const folder=draw('span','folder-name',projectName(item.project));
  folder.title=item.project||'未归类';
  controls.append(button('返回列表',()=>openReader(false),'icon-button back','back'),icon('folder'),folder);
  const share=button('MCP 共享',async ()=>{
    share.disabled=true;
    try {
      await modify(item,{shared:!item.shared});
      item.shared=!item.shared;
      update();
      toast(item.shared?'已开启 MCP 共享，允许指定跨项目检索':'已停止共享，仅在网页可见');
    } catch(e){toast(e.message);}
    share.disabled=false;
  },'toggle');
  const update=()=>{
    share.setAttribute('aria-checked',String(!!item.shared));
    share.title=(item.shared?'已开启。':'已关闭。') + sharingInfo + '关联记忆也受原对话共享状态限制。';
    share.setAttribute('aria-description',share.title);
  };
  share.setAttribute('role','switch');
  share.append(draw('i'));
  update();
  controls.append(share);
  if(!isMemory()) {
    const star=button(item.favorite?'取消收藏':'收藏',async ()=>{
      star.disabled=true;
      try {
        await modify(item,{favorite:!item.favorite});
        item.favorite=!item.favorite;
        const selected=list.querySelector('.entry[aria-current=true] .meta');
        if (selected) {
          selected.querySelector('.star')?.remove();
          if(item.favorite) selected.lastChild.before(icon('star'));
        }
        star.setAttribute('aria-pressed',String(item.favorite));
        star.title=item.favorite?'取消收藏':'收藏';
        star.setAttribute('aria-label',star.title);
        await loadStatus();
        if(state.view==='favorites') refresh();
      } catch(e){toast(e.message);}
      star.disabled=false;
    },'icon-button','star');
    star.setAttribute('aria-pressed',String(!!item.favorite));
    controls.append(star,button('重命名',()=>rename(item),'icon-button','edit'));
  } else {
    controls.append(button('编辑记忆',()=>editMemory(item),'icon-button','edit'),button('删除记忆',()=>removeMemory(item),'icon-button danger','trash'));
  }
  const title=draw('h2');
  highlighted(title,item.title);
  title.title=item.title;
  const meta=draw('div','row meta');
  meta.append(icon(item.source||'book'),draw('span','',names[item.source]||'记忆'),draw('span','',time(item.updated,true)));
  if(item.count!=null) meta.append(draw('span','',item.count+' 条消息'));
  if(!isMemory()){
    const go=button('继续对话',()=>{
      if(!item.shared&&item.source!=='web')return toast('这条会话已关闭共享，开启后才可发送给模型');
      location.href='/chat?from='+encodeURIComponent(item.id);
    },'continue-chat','chats');
    meta.append(go);
  }
  header.replaceChildren(controls,title,meta);
}
async function show(row,keepPosition=false) {
  const token=++detailToken;
  setActive(row.id); updateURL(row.id);
  try {
    if(isMemory()) {
      messagePage=null;
      reader.onscroll=null;
      detailBar(row);
      const content=draw('article','memo');
      const tools=draw('div','row');
      if (row.thread_id) tools.append(button('查看原对话',()=>{
        resetView(); renderNav(); refresh(row.thread_id);
      },'link','chats'));
      tools.append(button('复制记忆',()=>copyText(row.body),'icon-button','copy'));
      content.append(tools,draw('p','hint',row.layer+' · '+({active:'有效',doing:'进行中',done:'已完成',expired:'已过期',archived:'已归档'}[row.state]||'有效')),prose(row.body));
      if (row.revision) {
        const info=draw('details','versions');
        info.append(draw('summary','', (row.locked?'已手动接管':'自动提炼')+' · 共 '+row.revision+' 个版本'));
        for(const version of row.versions) {
          const note=draw('div');
          note.append(draw('p','',version.body),button('v'+version.revision+(version.revision===row.revision?' · 当前版本':' · 已被替代')+' · '+time(version.stamp,true)+' · 查看来源',()=>{
            resetView(); renderNav(); refresh(version.tid);
          },'link'));
          if (row.shared && version.body!==row.body) {
            note.append(button('恢复此版本',()=>{
              modal('恢复记忆版本',[draw('p','',version.body),draw('p','hint','将新增一个版本并锁定，后续自动提炼不会覆盖它。')],'确认恢复',async()=>{
                await api('ai',{op:'rollback',id:row.id,revision:version.revision});
                await refresh(row.id);
              });
            },'link'));
          }
          info.append(note);
        }
        content.append(info);
      }
      reader.replaceChildren(content);
      reader.scrollTop=0;
    } else {
      const current=keepPosition && messagePage?.item.id===row.id && messagePage.query===state.q ? messagePage : null;
      if (current?.preserve()) return current.update(row);
      if (!current) loadingThread(row);
      const data=await getPage(row.id,state.q?{q:state.q}:{});
      if (token!==detailToken) return;
      if (current?.preserve()) return current.update(data.thread);
      renderMessages(data);
    }
  } catch(e) {
    if(token===detailToken) {
      messagePage=null;
      reader.onscroll=null;
      header.replaceChildren(button('返回列表',()=>openReader(false),'icon-button','back'));
      empty(reader,'无法打开对话',e.message);
    }
  }
}
function modal(title,children,label,action,destructive=false) {
  $('dialog-title').textContent=title;
  $('form-error').hidden=true;
  $('fields').replaceChildren(...children);
  const cancel=button(label?'取消':'关闭',()=>dialog.close());
  $('actions').replaceChildren(cancel);
  if (label) {
    const submit=draw('button',destructive?'button remove':'button primary',label);
    submit.type='submit';
    $('actions').append(submit);
    $('form').onsubmit=async e=>{
      e.preventDefault(); submit.disabled=true;
      try { await action(); dialog.close(); }
      catch(err) {
        $('form-error').textContent=err.message;
        $('form-error').hidden=false;
      }
      submit.disabled=false;
    };
  } else $('form').onsubmit=e=>e.preventDefault();
  dialog.showModal();
  $('fields').querySelector('input,textarea')?.focus();
}
function field(title,input,value,placeholder='') {
  const label=draw('label','field',title);
  input.value=value||''; input.placeholder=placeholder;
  label.append(input); return label;
}
function rename(item) {
  const title=draw('input');
  title.maxLength=220;
  modal('重命名对话',[field('标题',title,item.title,'留空恢复原始标题')],'保存',async()=>{
    await modify(item,{title:title.value.trim()});
    refresh(item.id,true);
  });
}
function editMemory(item={}) {
  const title=draw('input'),body=draw('textarea'),project=draw('input'),choices=draw('datalist');
  title.maxLength=220; body.required=true; project.maxLength=4096;
  choices.id='paths';
  project.setAttribute('list','paths');
  for (const {project:p} of state.stats.projects) if (p) choices.append(new Option(p,p));
  const shared=draw('input'); shared.type='checkbox'; shared.checked=item.shared ?? true;
  const label=draw('label','row'); label.append(shared,'开启 MCP 共享');
  const fields=[field('标题',title,item.title,'留空时使用第一行内容'),field('内容',body,item.body),field('所属项目',project,item.project??state.project,'输入或选择项目路径，留空归入未归类'),choices,label,draw('p','hint',sharingInfo)];
  if(item.revision) fields.push(draw('p','hint','手动保存后，此条记忆将不再被自动更新。'));
  if(item.thread_id) fields.push(draw('p','hint','此记忆关联原对话。原对话关闭共享后，MCP 也无法检索此记忆。'));
  modal(item.id?'编辑记忆':'新建记忆',fields,'保存记忆',async()=>{
    if (body.value.length>80000) throw new Error('内容过长，请将记忆缩短至 80,000 字以内。');
    const res=await api('memory',{id:item.id,title:title.value.trim(),body:body.value,project:project.value.trim(),shared:shared.checked,thread_id:item.thread_id});
    toast('记忆已保存');
    if(!item.thread_id || isMemory()) {
      resetView('memories'); openReader(true); refresh(res.id);
    }
    loadStatus().catch(e=>toast(e.message));
  });
}
function removeMemory(item) {
  modal('删除记忆',[draw('p','','确定删除「'+item.title+'」？删除后无法恢复，原始对话不受影响。')],'删除',async()=>{
    await api('memory',{id:item.id,delete:true});
    refresh(); loadStatus().catch(e=>toast(e.message));
  },true);
}
$('close-dialog').onclick=()=>dialog.close();
$('new-memory').onclick=()=>editMemory();
$('sync-status').onclick=async ()=>{
  let data;
  try { data=await api('status'); } catch(e) {toast(e.message);return;}
  const inputs={};
  function option(key,label) {
    const el=draw('label','row'),box=draw('input');
    box.type='checkbox'; box.checked=data.options[key]; inputs[key]=box;
    el.append(box,label);return el;
  }
  modal('自动记忆与同步',[
    draw('p','sync-help',data.synced_at?'上次同步于 '+time(data.synced_at,true)+' · 每分钟更新':'尚未同步'),
    option('recall','根据当前话题自动检索'),
    option('cross','允许匹配另一客户端其他项目的高度相关内容'),
    option('learn','从用户明确表述中自动提炼和更新长期记忆'),
    draw('p','sync-help','自动记忆 '+data.automatic+' 条 · 本机 '+data.vector_backend+' 向量 '+data.vectors+' 条。关闭提炼会保留已有记忆。关闭自动检索后仍可通过 MCP 手动查询。'),
    draw('strong','','最近一次客户端钩子检索'),
    draw('p','sync-help','只统计客户端钩子请求，手动查询与 MCP 备用检索不计入。首次使用请在 Codex 设置的 Hooks 中检查 ai-memory 授权。'),
    ...data.sources.map(s=>{
      const e=data.events.find(x=>x.source===s.source);
      return draw('div','sync-help',names[s.source]+' · '+s.count+' 条对话 · '+(e?time(e.stamp,true)+' 命中 '+e.hits+' 条':'尚未收到请求'));
    }),
    draw('p','sync-help','仅检索已共享内容。检索片段会进入当前模型的上下文。关闭原对话的 MCP 共享会同时隐藏关联记忆。'),
    ...data.errors.map(error=>draw('p','danger',error))
  ],'保存设置',async()=>{
    await api('options',Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,v.checked])));
    await loadStatus();toast('自动记忆设置已更新');
  });
};
async function init() {
  const id=new URLSearchParams(location.search).get('thread');
  try {
    await loadStatus();
    if(id) openReader(true);
    await refresh(id);
  } catch(e) { empty(list,'无法连接本地服务',e.message); }
}
init();
