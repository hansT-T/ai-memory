'use strict';
const $ = id => document.getElementById(id);
const names = {codex:'Codex', antigravity:'Antigravity', web:'网页对话'};
const projectName = p => (p || '').split(/[\\/]/).filter(Boolean).pop() || p || '未归类';
const draw = (tag, cls='', value=null) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (value != null) e.textContent = value;
  return e;
};
function icon(id) {
  if(id==='web')id='chats';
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
  if(state.q||code.length>48000)highlighted(pre,code);
  else colorCode(pre,code);
  wrapper.append(bar,pre);
  return wrapper;
}
function colorCode(pre,code) {
  const pattern=/(\/\/[^\n]*|#[^\n]*)|("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')|\b(import|from|def|function|class|const|let|var|export|async|await|if|elif|else|for|in|while|try|except|catch|return|new|throw|true|false|null|True|False|None|SELECT|WHERE|FROM|INSERT|UPDATE|as|int|void|public|static)\b|\b(\d+(?:\.\d+)?)\b/g;
  let start=0,n=0;
  for(const m of code.matchAll(pattern)){
    if(++n>2500)break;
    pre.append(code.slice(start,m.index),draw('span',m[1]?'comment':m[2]?'string':m[3]?'keyword':'number',m[0]));
    start=m.index+m[0].length;
  }
  pre.append(code.slice(start));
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
