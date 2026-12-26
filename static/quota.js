'use strict';
(() => {
  const open=$('quota-open'),vendor=$('vendor');
  const sources=['codex','antigravity'];
  const login={in:'已登录',out:'未登录',other:'登录方式不支持',unknown:'登录状态未知',missing:'未找到 CLI'};
  const node=(tag,cls,text)=>{
    const el=document.createElement(tag);
    if(cls)el.className=cls;
    if(text!=null)el.textContent=text;
    return el;
  };
  const dialog=node('dialog');
  dialog.id='quota-panel';
  dialog.setAttribute('aria-labelledby','quota-heading');
  const heading=node('h2','','账号与额度');
  heading.id='quota-heading';
  const toolbar=node('div','quota-bar');
  const reload=node('button','','刷新额度'),close=node('button','','关闭');
  close.onclick=()=>dialog.close();
  toolbar.append(heading,reload,close);
  const body=node('div','quota-body');
  dialog.append(toolbar,body,node('small','quota-note','按当前设备时区显示重置时间。剩余 ≤ 20% 时提醒，不会自动切换模型。'));
  document.body.append(dialog);

  let data={sources:{}},started=0,serial=0,timer,error=false;
  const now=()=>data.now+(Date.now()-started)/1000;
  const stamp=seconds=>new Date(seconds*1000).toLocaleString('zh-CN',{
    month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false});
  const percent=n=>n>0&&n<0.1?'<0.1%':n<100&&n>99.9?'>99.9%':Number(n.toFixed(1))+'%';
  const expired=w=>w.reset!=null&&w.reset<=now();
  const live=r=>!error&&!r.timeout&&r.checked&&now()-r.checked<240;
  const warn=r=>live(r)&&(r.blocked||r.windows.some(w=>!expired(w)&&w.remaining<=20));
  function summary(source){
    const r=data.sources[source];
    if(error)return '额度查询失败';
    if(!r||(!r.checked&&r.pending))return '额度查询中…';
    if(!live(r))return '额度待刷新';
    if(r.login!=='in')return '额度 · '+login[r.login];
    if(r.blocked)return '额度受限';
    const windows=r.windows.filter(w=>w.primary&&!expired(w));
    const low=windows.sort((a,b)=>a.remaining-b.remaining)[0];
    if(!low)return r.pending?'额度查询中…':'查看额度';
    return (low.remaining===0?'额度已用完':low.remaining<=20?'额度不足':'额度')+' · '+low.period+' '+percent(low.remaining);
  }
  function card(source){
    const r=data.sources[source],box=node('section','quota-account');
    const title=node('div','quota-title');
    title.append(node('strong','',names[source]));
    box.append(title);
    if(error||!r||!live(r)){
      box.append(node('p','',error?'连接失败，请重试。':r?.pending?'正在从本机读取…':
        r?.timeout?'未收到结果，请检查宿主机进程并刷新。':'数据已过期，请刷新。'));
      return box;
    }
    title.append(node('span',r.login==='in'?'signed':'',login[r.login]),
      node('small','',r.pending?'正在刷新…':stamp(r.checked)+' 更新'));
    if(source==='antigravity'){
      const desktop=r.desktop==null?'未知':r.desktop?'在线':'未连接';
      box.append(node('small','quota-client','桌面连接'+desktop+' · 额度来自 agy 登录账号。请确认与桌面端账号一致。'));
    }
    if(r.login!=='in'){
      box.append(node('p','',source==='codex'?'请检查 Codex CLI 的 ChatGPT 登录状态。':'请检查 Antigravity CLI 的 Google 登录状态。'));
      return box;
    }
    if(r.blocked)box.append(node('p','quota-alert','客户端报告常规使用受限'));
    if(!r.windows.length)box.append(node('p','','未获取到额度，请检查客户端版本或网络后刷新。'));
    const groups=new Map();
    for(const w of r.windows){
      if(!groups.has(w.group))groups.set(w.group,[]);
      groups.get(w.group).push(w);
    }
    for(const [group,windows] of groups){
      if(groups.size>1||group!==names[source])box.append(node('div','quota-group',group));
      for(const w of windows.sort((a,b)=>Number(b.period==='5 小时')-Number(a.period==='5 小时'))){
        const old=expired(w),low=!old&&w.remaining<=20;
        const line=node('div','quota-line'+(low?' quota-low':''));
        const info=node('div','quota-info');
        const badge=w.remaining===0?'已用完':w.remaining<=20?'额度不足 · 剩余 '+percent(w.remaining):'剩余 '+percent(w.remaining);
        info.append(node('span','',w.period),node('b','',old?'等待刷新':badge));
        const bar=node('progress');
        bar.max=100;
        bar.setAttribute('aria-label',group+' '+w.period+'剩余比例');
        if(!old)bar.value=w.remaining;
        else bar.hidden=true;
        line.append(info,bar,node('small','',old?'已到重置时间':w.reset?stamp(w.reset)+' 重置':'未提供重置时间'));
        box.append(line);
      }
    }
    return box;
  }
  function render(){
    const current=vendor?.value;
    const low=sources.filter(s=>data.sources[s]&&warn(data.sources[s]));
    const selected=current&&data.sources[current];
    const label=current?summary(current):low.length?'额度提醒':'账号与额度';
    open.textContent=label;
    open.title='账号与额度 · '+(current?names[current]+' · ':'')+label;
    open.setAttribute('aria-label',open.title);
    open.classList.toggle('quota-alert',current?!!selected&&warn(selected):low.length>0);
    const alert=$('phone-alert');
    if(alert){
      const limited=selected&&live(selected)&&selected.windows.filter(w=>w.primary&&!expired(w)&&w.remaining<=20);
      alert.hidden=!selected||!warn(selected);
      alert.textContent=alert.hidden?'':selected.blocked?'受限':limited.length?percent(Math.min(...limited.map(w=>w.remaining))):'额度低';
      alert.setAttribute('aria-label',alert.hidden?'':'额度提醒 · '+label);
    }
    reload.disabled=!error&&sources.every(s=>data.sources[s]?.pending);
    reload.textContent=reload.disabled?'查询中…':'刷新额度';
    if(dialog.open)body.replaceChildren(...sources.map(card));
  }
  async function update(request){
    const run=++serial;
    clearTimeout(timer);
    try{
      const result=await api('quota',request);
      if(run!==serial)return;
      data=result;started=Date.now();error=false;
    }catch{
      if(run!==serial)return;
      error=true;
    }
    render();
    if(document.hidden)return;
    const pending=!error&&Object.values(data.sources).some(r=>r.pending);
    if(pending)timer=setTimeout(()=>update(),1600);
    else{
      const resets=Object.values(data.sources).flatMap(r=>r.windows.map(w=>w.reset)).filter(t=>t>now());
      const wait=Math.min(120,...resets.map(t=>Math.max(11,t-now()+1)));
      timer=setTimeout(()=>update({}),wait*1000);
    }
  }
  open.onclick=()=>{dialog.showModal();render();update({});};
  reload.onclick=()=>update({force:true});
  document.addEventListener('visibilitychange',()=>{
    clearTimeout(timer);
    if(!document.hidden)update({});
  });
  window.accountLimits={render,refresh:source=>update({force:true,source})};
  if(location.hash==='#quota')open.click();
  else update({});
})();
