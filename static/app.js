'use strict';
const $ = id => document.getElementById(id);
const names = {codex:'Codex', antigravity:'Antigravity'};
const views = {all:'全部对话', favorites:'我的收藏', memories:'记忆库'};
const list = $('list'), header = $('detail-head'), reader = $('messages'), dialog = $('dialog'), search = $('search');
const state = {view:'all', source:null, project:null, q:'', items:[], active:null, stats:null};
const isMemory = () => state.view === 'memories';
const projectName = p => (p || '').split(/[\\/]/).filter(Boolean).pop() || p || '未归类';
const draw = (tag, cls='', value=null) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (value != null) e.textContent = value;
  return e;
};
function icon(id) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const use = document.createElementNS(svg.namespaceURI, 'use');
  use.setAttribute('href', '#i-' + id);
  svg.setAttribute('class','icon ' + id);
  svg.setAttribute('aria-hidden','true');
  svg.append(use);
  return svg;
}
for (const e of document.querySelectorAll('[data-icon]')) e.append(icon(e.dataset.icon));
function button(label, action, cls='button', glyph='') {
  const el = draw('button', cls);
  el.type = 'button';
  if (glyph) el.append(icon(glyph));
  if (cls.includes('icon-button')) {
    el.title = label;
    el.setAttribute('aria-label', label);
  } else el.append(draw('span','',label));
  el.onclick = action;
  return el;
}
function time(ts, detailed=false) {
  if (!ts) return '';
  const d = new Date(ts*1000), now = new Date();
  const pad = n => String(n).padStart(2,'0');
  const hm = pad(d.getHours()) + ':' + pad(d.getMinutes());
  if (detailed) return d.getFullYear()+'年'+(d.getMonth()+1)+'月'+d.getDate()+'日 '+hm;
  if (d.toDateString() === now.toDateString()) return hm;
  now.setDate(now.getDate()-1);
  if (d.toDateString() === now.toDateString()) return '昨天';
  return (d.getFullYear() === new Date().getFullYear() ? '' : d.getFullYear()+'/')+(d.getMonth()+1)+'/'+d.getDate();
}
let toastTimer;
function toast(text) {
  clearTimeout(toastTimer);
  $('toast').textContent = text;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => $('toast').hidden = true, 3300);
}
async function api(route, body) {
  const res = await fetch('/api/'+route, body ? {
    method:'POST', headers:{'Content-Type':'application/json','X-Requested-With':'local-memory'}, body:JSON.stringify(body)
  } : {cache:'no-store'});
  const data = await res.json();
  if (!res.ok || data.error) throw new Error(data.error || '请求失败');
  return data;
}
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
    refresh(state.active);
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
function highlighted(el, text) {
  const q = state.q;
  if (!q || !text) { el.append(text || ''); return; }
  const target = String(text).toLowerCase(), query = q.toLowerCase();
  let i=0, offset=0, count=0;
  while ((i=target.indexOf(query,offset)) !== -1 && count++<300) {
    el.append(text.slice(offset,i),draw('mark','',text.slice(i,i+query.length)));
    offset=i+query.length;
  }
  el.append(text.slice(offset));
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
async function refresh(id=null) {
  const token=++listToken;
  ++detailToken;
  renderSearch();
  try {
    const data=await getItems();
    if (token!==listToken) return;
    $('count').textContent=data.total;
    state.items=data.items;
    list.replaceChildren();
    appendItems(data.items,data.total);
    if (!data.items.length) empty(list,state.q ? '没有匹配结果' : isMemory() ? '还没有记忆' : '没有对话');
    const item=state.items.find(x=>x.id===id) || (id && !isMemory() ? {id} : state.items[0]);
    if (item) await show(item);
    else {
      setActive(null);
      header.replaceChildren();
      updateURL(null);
      empty(reader,isMemory() ? '保存值得记住的内容' : '暂无可读对话',isMemory() ? '新建一条记忆，或在对话中将消息存为记忆。' : state.q || state.project!==null || state.source || state.view==='favorites' ? '试试其他关键词或筛选条件。' : '在左侧点击「同步对话」，导入本地记录。');
      if (isMemory()) reader.firstChild.append(button('新建记忆',()=>editMemory(),'button primary','plus'));
      openReader(false);
    }
  } catch(e) {
    if (token===listToken) {empty(list,'获取列表失败',e.message); header.replaceChildren(); reader.replaceChildren();}
  }
}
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
async function copyText(text) {
  try { await navigator.clipboard.writeText(text); }
  catch {
    const field=draw('textarea','copy-area');
    field.value=text;
    document.body.append(field); field.select();
    const copied=document.execCommand('copy');
    field.remove();
    if (!copied) return toast('请选中内容后手动复制');
  }
  toast('已复制');
}
// Only create known elements. Transcript text, links and image references stay inert.
function inlineText(el,text,bold=true) {
  const pattern=bold ? /`([^`\n]+)`|\*\*([^*\n]+)\*\*|\b__([^_\n]+)__\b/g : /`([^`\n]+)`/g;
  let offset=0;
  for (const token of text.matchAll(pattern)) {
    highlighted(el,text.slice(offset,token.index));
    if (token[1]) {
      const code=draw('code');
      highlighted(code,token[1]);
      el.append(code);
    } else {
      const strong=draw('strong');
      inlineText(strong,token[2] || token[3],false);
      el.append(strong);
    }
    offset=token.index+token[0].length;
  }
  highlighted(el,text.slice(offset));
}
function tableCells(line) {
  const cells=[];
  let cell='', inCode=false;
  for(let i=0;i<line.length;i++) {
    if(line[i]==='\\' && line[i+1]==='|') {cell+='|';i++;continue;}
    if(line[i]==='`') inCode=!inCode;
    if(line[i]==='|' && !inCode) {
      cells.push(cell.trim());
      if(cells.length>65) return [];
      cell='';
    } else cell+=line[i];
  }
  cells.push(cell.trim());
  if(!cells[0]) cells.shift();
  if(!cells.at(-1)) cells.pop();
  return cells;
}
function mdTable(lines,index) {
  const widths=tableCells(lines[index+1]);
  if(!widths.length || !widths.every(s=>/^:?-+:?$/.test(s))) return null;
  const labels=tableCells(lines[index]);
  if(widths.length!==labels.length) return null;
  const wrap=draw('div','table-wrap'), table=draw('table');
  const head=draw('thead'),body=draw('tbody');
  function row(cells,tag) {
    const tr=draw('tr');
    widths.forEach((width,i)=>{
      const cell=draw(tag);
      if (width.endsWith(':')) cell.className=width.startsWith(':')?'center':'right';
      inlineText(cell,cells[i] || '');
      tr.append(cell);
    });
    return tr;
  }
  head.append(row(labels,'th'));
  index+=2;
  while(lines[index]?.includes('|')) {
    const cells=tableCells(lines[index]);
    if(!cells.length || cells.length>widths.length) break;
    body.append(row(cells,'td'));
    index++;
  }
  table.append(head,body);
  wrap.append(table);
  return {wrap,index};
}
function codeBlock(language,code) {
  const wrapper=draw('div','code'),bar=draw('div','row');
  const label=draw('span'),pre=draw('pre');
  highlighted(label,language||'代码');
  bar.append(label,button('复制代码',()=>copyText(code),'icon-button','copy'));
  highlighted(pre,code);
  wrapper.append(bar,pre);
  return wrapper;
}
function prose(text) {
  const container=draw('div','prose');
  const lines=text.split(/\r?\n/);
  let paragraph=null,group=null;
  for (let i=0;i<lines.length;) {
    const line=lines[i++];
    if (!line.trim()) { paragraph=group=null; continue; }
    const fence=/^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
    if(fence) {
      const start=i;
      while(i<lines.length) {
        const end=lines[i].trim();
        if(end.startsWith(fence[1]) && /^(`+|~+)$/.test(end)) break;
        i++;
      }
      const raw=lines.slice(start,i).join('\n')+(i<lines.length && i>start?'\n':'');
      container.append(codeBlock(fence[2].trim(),raw));
      i++; paragraph=group=null;
      continue;
    }
    if(line.includes('|') && lines[i]?.includes('|') && lines[i].includes('-')) {
      const table=mdTable(lines,i-1);
      if(table) {
        container.append(table.wrap);
        i=table.index; paragraph=group=null;
        continue;
      }
    }
    const heading=/^ {0,3}(#{1,6})[ \t]+(.+)$/.exec(line);
    if(heading) {
      const title=draw('h'+Math.min(6,heading[1].length+2),'md-title');
      inlineText(title,heading[2]);
      container.append(title);
      paragraph=group=null;
      continue;
    }
    if(/^ {0,3}(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      container.append(draw('hr')); paragraph=group=null;
      continue;
    }
    if(/^ {0,3}>/.test(line)) {
      const quote=draw('blockquote');
      inlineText(quote,line.replace(/^ {0,3}> ?/,''));
      while(i<lines.length && /^ {0,3}>/.test(lines[i])) {
        quote.append('\n');
        inlineText(quote,lines[i++].replace(/^ {0,3}> ?/,''));
      }
      container.append(quote); paragraph=group=null;
      continue;
    }
    const bullet=/^\s*(?:[-+*]|(\d{1,9})[.)])[ \t]+(.+)$/.exec(line);
    if(bullet) {
      const tag=bullet[1]?'ol':'ul';
      if(group?.localName!==tag) {
        group=draw(tag);
        if(bullet[1]) group.start=Number(bullet[1]);
        container.append(group);
      }
      const li=draw('li');
      inlineText(li,bullet[2]);
      group.append(li);
      paragraph=null;
      continue;
    }
    group=null;
    if(!paragraph) {
      paragraph=draw('p');
      container.append(paragraph);
    } else paragraph.append('\n');
    inlineText(paragraph,line);
  }
  // A search can include literal Markdown delimiters or span two formatted elements.
  if(state.q && text.toLowerCase().includes(state.q.toLowerCase()) && !container.querySelector('mark')) {
    const excerpt=draw('div','literal-match');
    const at=text.toLowerCase().indexOf(state.q.toLowerCase());
    highlighted(excerpt,text.slice(Math.max(0,at-25),at+state.q.length+25));
    container.prepend(excerpt);
  }
  return container;
}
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
function renderMessages(item,messages,seq) {
  let first=0,last=0;
  function render(index) {
    first=Math.max(0,index-10);
    last=Math.min(messages.length,first+50);
    reader.replaceChildren();
    if (first>0) reader.append(button('查看更早的消息',()=>render(Math.max(0,first-40)),'load','up'));
    for (let i=first;i<last;i++) reader.append(messageCard(item,messages[i]));
    if (last<messages.length) reader.append(button('查看后续消息',()=>render(last),'load','down'));
    reader.scrollTop=0;
    if (index>0) reader.querySelectorAll('article')[index-first]?.scrollIntoView({block:'start'});
  }
  const hits=[];
  if(state.q) messages.forEach((m,i)=>{ if(m.text.toLowerCase().includes(state.q.toLowerCase())) hits.push(i); });
  let cursor=Math.max(0,hits.indexOf(messages.findIndex(m=>m.seq===seq)));
  if (!hits.length) { render(Math.max(0,messages.findIndex(m=>m.seq===seq))); return; }
  const info=draw('div','row matches'), label=draw('span');
  const jump=delta=>{
    cursor=(cursor+delta+hits.length)%hits.length;
    label.textContent='匹配消息 '+(cursor+1)+' / '+hits.length;
    render(hits[cursor]);
    reader.querySelectorAll('article')[hits[cursor]-first]?.querySelector('mark')?.scrollIntoView({block:'center'});
  };
  info.append(label,button('上一个匹配',()=>jump(-1),'icon-button','up'),button('下一个匹配',()=>jump(1),'icon-button','down'));
  header.append(info);
  jump(0);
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
  header.replaceChildren(controls,title,meta);
}
async function show(row) {
  const token=++detailToken;
  setActive(row.id); updateURL(row.id);
  try {
    if(isMemory()) {
      detailBar(row);
      const content=draw('article','memo');
      const tools=draw('div','row');
      if (row.thread_id) tools.append(button('查看原对话',()=>{
        resetView(); renderNav(); refresh(row.thread_id);
      },'link','chats'));
      tools.append(button('复制记忆',()=>copyText(row.body),'icon-button','copy'));
      content.append(tools,prose(row.body));
      if (row.revision) {
        const info=draw('details','versions');
        info.append(draw('summary','', (row.locked?'已手动接管':'自动提炼')+' · 共 '+row.revision+' 个版本'));
        for(const version of row.versions) {
          const note=draw('div');
          note.append(draw('p','',version.body),button('v'+version.revision+' · '+time(version.stamp,true)+' · 查看来源',()=>{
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
      const data=await api('thread?id='+encodeURIComponent(row.id));
      if (token!==detailToken) return;
      detailBar(data.thread);
      renderMessages(data.thread,data.messages,row.match);
    }
  } catch(e) {
    if(token===detailToken) {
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
    refresh(item.id);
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
