const kinds = {
  writing: {icon:'file', color:'mint', steps:['读取任务材料','提取关键信息','编写文档草稿','核对来源与交付格式']},
  analysis: {icon:'folder', color:'apricot', steps:['确认分析问题','整理输入资料','归纳发现与依据','核对结论与限制']},
  coding: {icon:'panel', color:'', steps:['确认需求与范围','检查项目结构','编写实现','检查运行结果']}
};
const secretary = {id:'secretary', name:'ChatGPT 秘书', brief:'解读留言、任务分级和提交审批。'};
let agents = [
  {id:'writer',name:'文档助理',type:'writing',brief:'整理周报、会议纪要与项目文档。'},
  {id:'analyst',name:'研究助理',type:'analysis',brief:'分析资料，提炼发现和行动建议。'}
];
const storageKey = 'ai-message-board.agent-demo.v1';
let live=document.documentElement.dataset.mode==='live', backendState=null, backendSignature='', mutationPending=false, readingAttachments=false, requestKey=null;
let view=new URLSearchParams(location.search).get('view')==='office'?'office':'all', expanded=1, editing=null, noticeTimer;
const esc = value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const now = ()=>new Date().toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'});
let archivedAgents=[], archivedSessions={};
const owner = t=>{
  const active=agents.find(a=>a.id===t.agent);
  const snap=(t.state!=='wait' && t.runs?.at(-1)?.role)||t.closedRole;
  if(snap && snap.id===t.agent)return {...snap,name:snap.name+(active?'':'（已删除）')};
  if(active)return active;
  const past=archivedAgents.find(a=>a.id===t.agent);
  return past?{...past,name:past.name+'（已删除）'}:{name:'待指派',type:'analysis'};
};
const route = t=>kinds[owner(t).type].steps;
const count = state=>tasks.filter(t=>matches(t,state)).length;
function matches(t,v){
  if(v==='wait')return ['wait','review','clarify','plan_error','exec_error'].includes(t.state);
  if(v==='run')return ['run','connecting'].includes(t.state);
  return v==='all'||t.state===v;
}
const activeOwner=t=>t.state==='planning'?'secretary':['connecting','run'].includes(t.state)?t.agent:null;
const livePlugin=()=>backendState?.plugins.find(p=>p.id===backendState.active);
const pluginName=()=>livePlugin()?.name||'执行插件已停用';
const timeFormatter=new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'});
const logTime=time=>live?timeFormatter.format(new Date(time)):time;
const taskStage=t=>live?t.current:t.state==='run'?route(t)[t.step]:t.state==='wait'?'等你批准':t.state==='review'?'等你验收':'已验收';
function toast(message){
  $('notice').textContent=message;
  $('notice').classList.remove('hidden');
  clearTimeout(noticeTimer);
  noticeTimer=setTimeout(()=>$('notice').classList.add('hidden'),3200);
}
for(const task of tasks){
  task.agent=task.id===2?'analyst':'writer';
  task.step=task.state==='done'?4:task.state==='run'?2:0;
  task.log=[{time:task.time,text:'ChatGPT 秘书已解读留言并提交审批'}];
  if(task.state!=='wait'){
    task.log.push({time:task.time,text:'你已批准，文档助理接手'});
    for(const step of route(task).slice(0,task.step)) task.log.push({time:task.time,text:'已完成 · '+step});
    if(task.state==='done') task.log.push({time:task.time,text:'你已验收示例结果'});
  }
}
try{
  const saved=JSON.parse(localStorage.getItem(storageKey));
  if(saved && Array.isArray(saved.agents) && Array.isArray(saved.tasks) &&
     saved.agents.every(a=>Object.hasOwn(kinds,a.type)) && saved.tasks.every(t=>(!t.agent||[...saved.agents,...(saved.archivedAgents||[])].some(a=>a.id===t.agent))&&Array.isArray(t.log))){
    agents=saved.agents;
    archivedAgents=saved.archivedAgents||[];archivedSessions=saved.archivedSessions||{};
    tasks.splice(0,tasks.length,...saved.tasks);
  }
}catch{toast('无法读取本地记录，已打开示例工作区')}
function commit(message){
  if(live){
    return mutate('/api/agents',{previous:backendState.agents,agents},message);
  }
  try{localStorage.setItem(storageKey,JSON.stringify({agents,tasks,archivedAgents,archivedSessions}))}
  catch{message+=' · 本次更改仅在当前页面有效'}
  render();
  toast(message);
}
function latestTime(t){return t.log[t.log.length-1].time}
function progress(t){
  if(live)return `<div class="meterLabel"><span>${esc(t.current)}</span></div>`;
  const steps=route(t);
  return `<div class="meterLabel"><span>${esc(steps[t.step]||'已完成全部步骤')}</span><span>${t.step}/${steps.length} 已完成</span></div>
    <div aria-hidden="true" class="segments">${steps.map((_,i)=>`<i class="${i<t.step?'filled':i===t.step?'current':''}"></i>`).join('')}</div>`;
}
function agentCard(a){
  const isSecretary=a.id===secretary.id;
  const runs=[...(backendState?.officeTasks||[]),...tasks].filter(t=>activeOwner(t)===a.id);
  const pending=tasks.filter(t=>t.state==='wait'&&t.agent===a.id).length;
  const style=isSecretary?{icon:'spark',color:''}:kinds[a.type];
  const notes=isSecretary?`${tasks.filter(t=>t.state==='wait').length} 张任务卡已提交审批`:pending?`${pending} 项任务等待你批准`:'可接收新任务';
  return `<article class="agentCard ${runs.length?'busy':''}"><div class="agentHeader"><div class="agentIdentity">
    <span class="tile ${style.color}">${icon(style.icon)}</span><div><strong>${esc(a.name)}</strong><small>${isSecretary?'ChatGPT':live?esc(backendState?.defaults?.[a.id]||pluginName()):esc(a.defaultProfile||'ZCode / GLM')}</small></div></div>
    <span class="signal">${runs.length?'● 工作中':'待命'}</span></div>
    ${view==='team'?`<p class="agentDesc">${esc(a.brief)}</p>`:''}
    ${runs.length?runs.map(t=>t.flow?`<a class="miniRun" href="/studio.html#${esc(t.flow)}/${esc(t.id)}"><strong>${esc(t.title)} ›</strong><small>${esc(t.current)}</small></a>`:`<button class="miniRun" data-task="${t.id}"><strong>${esc(t.title)} ›</strong>${progress(t)}<span class="sub">最近更新 ${esc(logTime(latestTime(t)))}</span></button>`).join(''):`<p class="agentRest">${notes}</p>`}</article>`;
}
function render(){
  const list=tasks.filter(t=>matches(t,view));
  const busyIds=new Set([...(backendState?.officeTasks||[]),...tasks].map(activeOwner).filter(Boolean));
  const roster=[secretary,...agents].sort((a,b)=>Number(busyIds.has(b.id))-Number(busyIds.has(a.id)));
  const isOffice=view==='office';
  $('office').classList.toggle('hidden',!isOffice);
  document.querySelector('.hero').classList.toggle('hidden',isOffice);
  if(isOffice)renderOffice();
  else {stopTyping();peekAgent=null}
  const name=views.find(v=>v[0]===view)[1];
  $('currentView').textContent=name;
  $('liveLink').classList.toggle('hidden',live);
  $('modeLabel').textContent=live?(backendState?'真实工作区':'正在连接'):'交互原型';
  $('mobileMode').textContent=$('modeLabel').textContent;
  for(const id of ['pluginSettings','mobilePlugins','attachLabel'])$(id).classList.toggle('hidden',!live);
  if(live)$('send').disabled=!backendState||!$('message').value.trim();

  $('title').textContent=view==='all'?'我的工作台':view==='team'?'我的 Agent':name;
  $('subtitle').textContent=view==='all'?`${busyIds.size} 位 Agent 正在工作，${count('wait')} 项任务等你处理。`:
    {wait:'审批执行计划，或验收 Agent 提交的结果。',run:'查看负责人、当前步骤和最近一次更新。',done:'回顾已验收的任务与执行记录。',team:'管理 Agent 的职责，查看正在进行的工作。'}[view];
  $('nav').innerHTML=views.map(([key,label,symbol])=>{
    const number=key==='team'?roster.length:count(key);
    return `<button data-view="${key}" class="${view===key?'active':''}" ${view===key?'aria-current="page"':''}>${icon(symbol)}${label}${key==='all'||key==='office'?'':`<span class="count">${number}</span>`}</button>`;
  }).join('');
  $('team').classList.toggle('hidden',view!=='all'&&view!=='team');
  $('composer').classList.toggle('hidden',view!=='all');
  $('teamCount').textContent=`${live?'真实工作区':'模拟工作区'} · ${busyIds.size} 位工作中 · ${roster.length-busyIds.size} 位待命`;
  $('agentList').innerHTML=roster.map(agentCard).join('');
  $('section').classList.toggle('hidden',view==='team'||isOffice);
  $('queue').classList.toggle('hidden',view==='team'||isOffice);
  $('section').innerHTML=(view==='all'?'近期任务':'任务列表')+`<span>${list.length}</span>`;
  $('queue').innerHTML=list.map(t=>{
    const status=taskStage(t);
    return `<article class="task"><button class="taskButton" data-open="${t.id}" aria-expanded="${expanded===t.id}">
      <span class="tile ${t.color}">${icon(t.icon)}</span><span><span class="taskName">${esc(t.title)}</span>
      <span class="sub">${esc(t.priority)} · ${esc(t.state==='planning'?'ChatGPT 秘书':owner(t).name)} · ${esc(status)}</span></span>
      <span class="badge ${t.state}">${stateNames[t.state]}</span>${icon('down','chev')}</button>${expanded===t.id?detail(t):''}</article>`;
  }).join('')||'<div class="empty">这里暂时没有任务</div>';
}
function detail(t){
  const assigned=agents.some(a=>a.id===t.agent);
  const button=(action,label,cls)=>`<button data-id="${t.id}" data-action="${action}" class="${cls}">${label}</button>`;
  let controls='';
  if(t.state==='wait') controls=button('edit','修改 / 指派','secondary')+button('approve','批准并执行','primary');
  if(t.state==='run') controls=button('advance','演示下一步','secondary');
  if(t.state==='review') controls=button('accept','验收示例结果','primary');
  if(live){
    if(t.state==='wait'||t.state==='exec_error'){
      const approve=livePlugin()?button('approve',t.state==='wait'?'批准并执行':'重新批准并执行','primary'):
        '<button class="primary" disabled>请先启用插件</button>';
      controls=button('edit','修改 / 指派','secondary')+(t.state==='wait'?button('return','退回','secondary'):'')+approve;
    }
    if(t.state==='plan_error')controls=button('retry_plan','重新解读','secondary');
    if(t.state==='clarify')controls=button('clarify','补充信息','primary');
    if(t.state==='run')controls='';
    if(t.state==='review')controls=button('accept','验收结果','primary');
  }
  if(!assigned && ['wait','exec_error'].includes(t.state))controls=button('edit','重新指派','secondary')+(live&&t.state==='wait'?button('return','退回','secondary'):'');
  return `<section class="detail"><blockquote>${esc(t.raw)}</blockquote><div class="summary">✧ &nbsp;ChatGPT 秘书解读</div>
    <p>${esc(t.plan||t.current||'')}</p>
    ${t.attachments?.length?`<p class="quiet">审阅材料 · ${t.attachments.map(esc).join('、')}</p>`:''}<div class="tags"><span class="tag">${esc(t.scope)}</span><span class="tag">${esc(t.reason)}</span></div>
    <div class="runCard"><header><span>任务动态</span><span class="quiet">${live?esc(t.model||t.pluginName||'ChatGPT'):'模拟记录'}</span></header>
    ${t.state==='run'?progress(t):''}
    ${t.session?`<p class="quiet">会话 · ${esc(t.session)}</p>`:''}<ul class="log">${t.log.map(e=>`<li><time>${esc(logTime(e.time))}</time><span>${esc(e.text)}</span></li>`).join('')}</ul></div>
    ${live&&t.result?`<details class="runCard" open><summary>执行结果</summary><pre class="resultText">${esc(t.result)}</pre><button data-id="${t.id}" data-action="download" class="secondary">下载结果</button></details>`:''}
    ${(t.runs||[]).map(r=>approvalDetails(r)).join('')}${t.closedRole?approvalDetails({role:t.closedRole},t.legacyRole?'编辑前留存的配置':'归档时的 Agent 配置'):''}<div class="actions"><span class="quiet">${live?esc((['wait','exec_error'].includes(t.state)?backendState?.defaults?.[t.agent]:t.pluginName)||pluginName())+' · ':''}执行 Agent · ${esc(owner(t).name)}${!live&&(t.state==='done'||t.state==='review')?`<br>示例交付物 · ${esc(t.out)}`:''}</span>
    <div class="actionsLeft">${controls}</div></div></section>`;
}
$('date').textContent=new Intl.DateTimeFormat('zh-CN',{month:'long',day:'numeric',weekday:'long'}).format(new Date());
$('nav').onclick=e=>{
  const b=e.target.closest('[data-view]');
  if(!b)return;
  view=b.dataset.view;
  expanded=tasks.find(t=>matches(t,view))?.id;
  render();
};
$('agentList').onclick=e=>{
  const b=e.target.closest('[data-task]');
  if(!b)return;
  expanded=Number(b.dataset.task);
  const task=tasks.find(t=>t.id===expanded);
  view=matches(task,'run')?'run':'all';
  render();
  $('queue').querySelector(`[data-open="${expanded}"]`).focus();
};
let agentEdit=null;
function prepareAgentForm(agent=null){
  $('agentForm').reset();
  $('agentName').setCustomValidity('');
  $('skillsField').classList.toggle('hidden',!live&&!agent);
  $('agentHeading').textContent=agent?'编辑 Agent':'创建 Agent';
  $('saveAgent').textContent=agent?'保存修改':'创建 Agent';
  $('agentModelField').hidden=!agent;
  $('agentHarness').classList.toggle('hidden',!live||!agent);
  $('agentType').closest('label').hidden=!!agent;
  $('agentHint').textContent=agent?'新配置在下次审批时生效。':'职责和技能随获批任务交给执行模型。';
}
$('newAgent').onclick=()=>{
  requestedSeat=null;agentEdit=null;prepareAgentForm();$('agentDialog').showModal();
};
async function openAgentEdit(id){
  const agent=agents.find(a=>a.id===id);
  if(!agent)return;
  const preferred=(live?backendState.defaults?.[id]:agent.defaultProfile)||'';
  const previous=structuredClone(agent);
  let models;
  try{
    models=live?(await boardRequest('/api/agents/edit-options',{})).profiles:
      [{id:'zcode/glm',name:'ZCode / GLM（模拟）'},{id:'codex/gpt',name:'ChatGPT（模拟）'}];
  }catch(err){toast(err.message);return}
  if($('agentDialog').open)return;
  agentEdit={previous,previousDefault:preferred};
  prepareAgentForm(agent);
  $('agentName').value=agent.name;$('agentBrief').value=agent.brief;
  $('agentSkills').value=(agent.skills||[]).join('、');
  if(preferred&&!models.some(m=>m.id===preferred))models.push({id:preferred,name:preferred+'（当前不可用）'});
  $('agentModel').innerHTML='<option value="">派单时选择</option>'+models.map(m=>`<option value="${esc(m.id)}">${esc(m.name)}</option>`).join('');
  $('agentModel').value=preferred;$('agentDialog').showModal();
}
$('cancelAgent').onclick=()=>$('agentDialog').close();
$('agentName').oninput=()=>$('agentName').setCustomValidity('');
$('agentForm').onsubmit=async e=>{
  e.preventDefault();
  const name=$('agentName').value.trim(), brief=$('agentBrief').value.trim();
  if(!name||!brief){toast('请填写名称和职责说明');return}
  if(name==='AI 秘书'||[secretary,...agents].some(a=>a.id!==agentEdit?.previous.id&&a.name===name)){
    $('agentName').setCustomValidity('该名称已被使用，请换一个名称');
    $('agentName').reportValidity();return;
  }
  if(live&&(!backendState||mutationPending))return;
  const skills=$('agentSkills').value.split(/[，、,]/).map(s=>s.trim()).filter(Boolean);
  if(skills.length>8||skills.some(s=>Array.from(s).length>32)){
    $('agentHint').textContent='最多填写 8 项技能，每项最多 32 个字符。';return;
  }
  if(agentEdit){
    const {previous,previousDefault}=agentEdit;
    const preferred=$('agentModel').value;
    $('saveAgent').disabled=true;
    try{
      if(live){
        await boardRequest('/api/agents/edit',{id:previous.id,previous,previousDefault,name,brief,skills,default:preferred});
        applyBoard(await boardRequest('/api/state'),true);
      }else{
        const agent=agents.find(a=>a.id===previous.id);
        for(const t of tasks.filter(t=>t.agent===previous.id && ['run','review','done'].includes(t.state)&&!t.runs?.length)){
          t.runs=[{role:{...previous,defaultProfile:previousDefault},profile:previousDefault||'模拟插件'}];
        }
        Object.assign(agent,{name,brief,skills,defaultProfile:preferred});commit('工位配置已保存');
      }
      $('agentDialog').close();toast('工位配置已保存');
    }catch(err){$('agentHint').textContent=err.message}
    finally{$('saveAgent').disabled=false}
    return;
  }
  if(requestedSeat!==null&&officeRoster().some(a=>a.seat===requestedSeat)){
    toast('该工位已被占用，请重新选择');return;
  }
  const newAgent={id:crypto.randomUUID(),name,brief,type:$('agentType').value,seat:requestedSeat??freeSeat()};
  if(live)newAgent.skills=skills;
  agents.push(newAgent);
  if(view==='office'){leaveLinkedSeat();selectedAgent=newAgent.id;room=Math.floor(newAgent.seat/4)}
  $('agentDialog').close();
  commit('Agent 已创建，可在任务卡中指派');
};
$('queue').onclick=e=>{
  const b=e.target.closest('button');
  if(!b)return;
  if(b.dataset.open){
    const id=Number(b.dataset.open);
    expanded=expanded===id?null:id;
    render();
    $('queue').querySelector(`[data-open="${id}"]`).focus();
    return;
  }
  const t=tasks.find(t=>t.id===Number(b.dataset.id));
  if(!t)return;
  if(live&&b.dataset.action!=='edit'){
    const op=b.dataset.action;
    if(op==='download'){
      const url=URL.createObjectURL(new Blob([t.result],{type:'text/markdown;charset=utf-8'}));
      const link=document.createElement('a');link.href=url;link.download='结果.md';link.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);return;
    }
    const preferred=backendState?.defaults?.[t.agent]||'';
    const body={id:t.id,version:t.version,action:op,plugin:preferred?preferred.split('/')[0]:livePlugin()?.id,profile:preferred};
    if(op==='clarify'){
      const text=window.prompt('请补充秘书需要的信息');
      if(!text?.trim())return;
      body.text=text;
    }
    if(op==='approve'&&!livePlugin())return;
    mutate('/api/task',body);

    return;
  }
  const record=text=>t.log.push({time:now(),text});
  switch(b.dataset.action){
    case 'edit':
      if(t.state!=='wait'&&t.state!=='exec_error')return;
      if(!agents.length){toast('请先创建执行 Agent');return}
      editing=t;
      $('instruction').value=t.plan;$('priority').value=t.priority;
      $('executor').innerHTML=agents.map(a=>`<option value="${esc(a.id)}">${esc(a.name)}</option>`).join('');
      if(agents.some(a=>a.id===t.agent))$('executor').value=t.agent;
      $('editor').showModal(); break;
    case 'approve':
      if(t.state!=='wait')return;
      const agent=agents.find(a=>a.id===t.agent);
      t.runs=[{role:{...agent,defaultProfile:agent.defaultProfile||''},profile:agent.defaultProfile||'模拟插件'}];
      t.state='run';t.step=0;
      record('你已批准，'+owner(t).name+'接手');
      commit('已模拟派发给'+owner(t).name);break;
    case 'advance':
      if(t.state!=='run')return;
      record(owner(t).name+'已完成 · '+route(t)[t.step]);
      t.step++;
      if(t.step===route(t).length){
        t.state='review';
        record('示例结果已提交，等待你验收');
      }
      commit(t.state==='review'?'模拟执行结束，请在「等我处理」中验收':'已推进一个模拟步骤');break;
    case 'accept':
      if(t.state!=='review')return;
      t.state='done';record('你已验收示例结果');commit('任务已归档');break;
  }
};
$('editForm').onsubmit=e=>{
  e.preventDefault();
  const plan=$('instruction').value.trim();
  if(!plan){toast('请填写执行说明');return}
  if(live){
    $('editor').close();
    mutate('/api/task',{id:editing.id,version:editing.version,action:'edit',plan,
      priority:$('priority').value,agent:$('executor').value},'任务卡已更新');
    return;
  }
  editing.plan=plan;
  if(editing.priority!==$('priority').value)editing.reason='你已调整优先级';
  editing.priority=$('priority').value;
  editing.agent=$('executor').value;
  editing.log.push({time:now(),text:'任务卡已修改，拟指派给'+owner(editing).name});
  $('editor').close();commit('任务卡已更新，等待批准');
};
$('cancel').onclick=()=>$('editor').close();
$('attachments').onchange=()=>{
  requestKey=null;
  const names=[...$('attachments').files].map(file=>file.name);
  $('attachmentNames').textContent=names.join('、');
  $('attachmentNames').classList.toggle('hidden',!names.length);
};
$('attachLabel').onkeydown=e=>{
  if(e.key==='Enter'||e.key===' '){e.preventDefault();$('attachments').click()}
};
$('message').oninput=()=>{requestKey=null;$('send').disabled=!$('message').value.trim()};
$('composer').onsubmit=async e=>{
  e.preventDefault();
  const raw=$('message').value.trim();
  if(!raw)return;
  if(live){
    if(!backendState||mutationPending||readingAttachments)return;
    const files=[...$('attachments').files];
    if(files.length>5||files.some(file=>file.size>160000)){
      toast('最多支持 5 份文本附件，合计不超过 4 万字符');return;
    }
    requestKey??=crypto.randomUUID();
    const key=requestKey;
    let attachments;
    readingAttachments=true;
    try{attachments=await Promise.all(files.map(async file=>({name:file.name,text:await file.text()})))}
    catch{toast('无法读取附件，请重新选择');return}
    finally{readingAttachments=false}
    if(key!==requestKey)return;
    mutate('/api/message',{text:raw,key,attachments},'已交给 ChatGPT 秘书',result=>{
      expanded=result.id;requestKey=null;
      if($('message').value.trim()===raw)$('message').value='';
      $('attachments').value='';$('attachments').onchange();
      $('send').disabled=!$('message').value.trim();
    });
    return;
  }
  const id=Math.max(0,...tasks.map(t=>t.id))+1;
  tasks.unshift({id,title:Array.from(raw).slice(0,22).join('')+(Array.from(raw).length>22?'…':''),raw,
    plan:'请在「修改 / 指派」中补充预期交付物和验收条件。',priority:'P2 常规',reason:'示例分级，可修改',scope:'范围待确认',
    out:'任务结果（示例）',state:'wait',time:now(),icon:'bubble',color:'',agent:agents[0]?.id||'',step:0,
    log:[{time:now(),text:'ChatGPT 秘书已生成示例任务卡，等待审批'}]});
  expanded=id;$('message').value='';$('send').disabled=true;commit('已生成示例任务卡');
};
async function boardRequest(path, body){
  const options={signal:AbortSignal.timeout(12000)};
  if(body!==undefined)Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const response=await fetch(path,options);
  if(!response.ok){
    const error=await response.json().catch(()=>({}));
    throw new Error(error.error||'留言板服务不可用');
  }
  return response.json();
}
function applyBoard(data, force=false){
  const signature=JSON.stringify(data);
  if(signature===backendSignature&&!force)return;
  backendSignature=signature;
  backendState=data;
  $('studioLink').hidden=false;
  agents=structuredClone(data.agents);
  archivedAgents=data.archivedAgents||[];
  tasks.splice(0,tasks.length,...data.tasks);
  render();
}
async function mutate(path,body,message,onSuccess){
  if(mutationPending)return;
  mutationPending=true;
  try{
    const result=await boardRequest(path,body);
    onSuccess?.(result);
    applyBoard(await boardRequest('/api/state'),true);
    if(message)toast(message);
  }catch(error){
    if(path==='/api/agents'&&backendState)applyBoard(backendState,true);
    toast(error.message);
  }finally{mutationPending=false}
}
function showPlugins(){
  if(!backendState)return;
  $('pluginSelect').innerHTML='<option value="">停用执行插件</option>'+backendState.plugins.map(p=>
    `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');
  $('pluginSelect').value=livePlugin()?.id||'';
  $('pluginsDialog').showModal();
}
$('pluginSettings').onclick=$('mobilePlugins').onclick=showPlugins;
$('closePlugins').onclick=()=>$('pluginsDialog').close();
$('pluginsForm').onsubmit=e=>{
  e.preventDefault();
  $('pluginsDialog').close();
  mutate('/api/plugin',{plugin:$('pluginSelect').value},'执行插件设置已保存');
};
async function pollBoard(){
  if(!mutationPending){
    try{
      const data=await boardRequest('/api/state');
      if(!mutationPending){
        if(!backendState)expanded=data.tasks[0]?.id;
        applyBoard(data);
      }
    }catch{
      $('modeLabel').textContent='服务已断开，正在重连';
      $('mobileMode').textContent='正在重连';
      backendSignature='';
    }
  }
  setTimeout(pollBoard,1000);
}
if(live){
  tasks.length=0;
  expanded=null;
  render();
  pollBoard();
}else{
  render();
}

$('agentHarness').onclick=()=>harnessManager.open(async choice=>{
  const select=$('agentModel'),previous=select.value;
  const {profiles}=await boardRequest('/api/agents/edit-options',{});
  for(const p of profiles){
    if(![...select.options].some(o=>o.value===p.id))select.add(new Option(p.name,p.id));
  }
  select.value=profiles.some(p=>p.id===choice)?choice:previous;
  if(choice&&select.value!==choice)$('agentHint').textContent='请在项目协作的工位与连接中启用该插件。';
},$('agentModel').value.split('/')[0]);
$('pluginHarness').onclick=()=>harnessManager.open(async()=>{
  const previous=$('pluginSelect').value;
  applyBoard(await boardRequest('/api/state'),true);
  for(const p of backendState.plugins){
    if(![...$('pluginSelect').options].some(o=>o.value===p.id))$('pluginSelect').add(new Option(p.name,p.id));
  }
  $('pluginSelect').value=previous;
});
