const seatsPerRoom=4;
let room=0, selectedAgent='writer';
let peekAgent=null, typingTimer=null;
const reducedMotion=matchMedia('(prefers-reduced-motion: reduce)');
const seatsXY=[[104,83],[270,83],[104,155],[270,155]];
const profiles={
  secretary:{skills:['留言解读','优先级判断'],tools:['读取留言','生成任务卡']},
  writing:{skills:['材料摘要','文档编排'],tools:['读取材料','写入草稿']},
  analysis:{skills:['资料分析','结论核验'],tools:['读取材料','整理依据']},
  coding:{skills:['代码实现','验证结果'],tools:['读取项目','编辑文件','运行检查']}
};
function seatNumbers(){
  const occupied=new Set([0]);
  for(const agent of agents){
    if(Number.isSafeInteger(agent.seat)&&agent.seat>0&&!occupied.has(agent.seat)) occupied.add(agent.seat);
    else delete agent.seat;
  }
  for(const agent of agents){
    if(agent.seat)continue;
    let seat=1;
    while(occupied.has(seat))seat++;
    agent.seat=seat;occupied.add(seat);
  }
  return occupied;
}
function freeSeat(){
  const occupied=seatNumbers();
  let seat=1;while(occupied.has(seat))seat++;
  return seat;
}
function seatName(i){return `${Math.floor(i/4)+1}F · ${String(i%4+1).padStart(2,'0')} 号工位`}
function officeRoster(){seatNumbers();return [{...secretary,name:live?'AI 秘书':secretary.name,seat:0,type:'secretary'},...agents]}
function readOfficeLink(){
  const query=new URLSearchParams(location.search);
  const agent=query.get('agent'),flow=query.get('flow'),task=query.get('task');
  return query.get('view')==='office'&&agent&&flow&&task?{agent,flow,task}:null;
}
let originTask=readOfficeLink(),linkedSeat=null;
function leaveLinkedSeat(){
  if(!originTask)return;
  originTask=null;linkedSeat=null;
  const url=new URL(location.href);
  for(const param of ['agent','flow','task'])url.searchParams.delete(param);
  history.replaceState(null,'',url);
}
function showOriginCard(item,agent){
  const panel=$('originCard');
  panel.hidden=!originTask||!backendState;
  if(panel.hidden)return;
  const path='/studio.html#'+encodeURIComponent(originTask.flow)+'/'+encodeURIComponent(originTask.task);
  const canReview=item&&['review','committed'].includes(item.state);
  const title=item?.title||'来源任务卡';
  const message=!agent?'原负责人已离开工位':!item?'任务已移除或取消指派':
    item.agent!==agent.id?'这张任务卡已改派给其他 Agent':item.current;
  const time=item?.updatedAt?' · '+logTime(item.updatedAt):'';
  const feedback=item?.feedback?.length?`<p>待处理批注 · ${item.feedback.map(esc).join('；')}</p>`:'';
  const round=item?.attempt?' · 第 '+item.attempt+' 轮':'';
  panel.innerHTML=`<div><small>来自项目协作${item?' · '+esc(item.project):''}${round}</small><h3>${esc(title)}</h3>
    <p>${esc(message)}${esc(time)}</p>${feedback}</div><div class="originActions"><a class="secondary" href="${path}">返回任务卡</a>
    ${canReview?`<a class="primary" href="${path}/diff">审这张卡的 Diff</a>`:''}</div>`;
}
function renderAttention(){
  $('attention').hidden=!live;
  if(!live)return;
  const kinds={wait:'待我审批',review:'待验收',clarify:'待补充',plan_error:'执行受阻',exec_error:'执行受阻'};
  const rows=[...(backendState?.attention||[]),...tasks.filter(t=>kinds[t.state]).map(t=>({
    title:t.title,kind:kinds[t.state],project:'留言工作台',task:t.id,updatedAt:t.log?.at(-1)?.time
  }))].sort((a,b)=>(b.updatedAt||'').localeCompare(a.updatedAt||''));
  $('attentionCount').textContent=rows.length;
  const list=$('attentionList');
  const html=rows.map(r=>{
    const content=`<b>${esc(r.kind)}</b><span>${esc(r.title)}</span><small>${esc(r.project)}</small>`;
    return r.target?`<a href="${esc(r.target)}">${content}</a>`:`<button data-inbox-task="${r.task}">${content}</button>`;
  }).join('')||'<p>当前没有待处理事项</p>';
  if(list.innerHTML!==html)list.innerHTML=html;
}
$('attentionList').onclick=e=>{
  const btn=e.target.closest('[data-inbox-task]');
  if(!btn)return;
  expanded=Number(btn.dataset.inboxTask);view='all';render();
  $('queue').querySelector(`[data-open="${expanded}"]`)?.focus();
};
function renderOffice(){
  renderAttention();
  $('pastAgents').hidden=!archivedAgents.length;
  const roster=officeRoster();
  const linkedAgent=originTask&&roster.find(a=>a.id===originTask.agent);
  if(backendState&&linkedAgent&&linkedSeat!==linkedAgent.seat){
    linkedSeat=linkedAgent.seat;selectedAgent=linkedAgent.id;peekAgent=linkedAgent.id;
    room=Math.floor(linkedSeat/seatsPerRoom);
  }
  const lastRoom=Math.floor(Math.max(...roster.map(a=>a.seat))/seatsPerRoom);
  room=Math.min(room,lastRoom);
  const people=roster.filter(a=>Math.floor(a.seat/4)===room);
  const officeTasks=[...(backendState?.officeTasks||[]),...tasks];
  const busy=new Set(officeTasks.map(activeOwner).filter(Boolean));
  const originItem=originTask&&backendState?.officeTasks.find(t=>t.flow===originTask.flow&&t.id===originTask.task);
  showOriginCard(originItem,linkedAgent);
  const selected=originTask&&!linkedAgent?null:people.find(a=>a.id===selectedAgent)||people[0];
  selectedAgent=selected?.id;
  $('officeStatus').textContent=`${roster.length} 位成员 · ${busy.size} 位工作中 · ${live?'真实工作区':'模拟工作区'}`;
  $('roomName').textContent=`${room+1}F　协作办公区`;
  $('prevRoom').disabled=room===0;$('nextRoom').disabled=room>=lastRoom;
  const stations=seatsXY.map((_,i)=>people.find(a=>a.seat%4===i));
  stopTyping();
  let frame=0;
  drawRoom(stations,busy,selectedAgent,frame);
  if(!document.hidden && !reducedMotion.matches && stations.some(a=>a&&busy.has(a.id))){
    typingTimer=setInterval(()=>{
      frame=(frame+1)%8;
      drawRoom(stations,busy,selectedAgent,frame);
    },170);
  }
  if(peekAgent!==selectedAgent)peekAgent=null;
  $('stations').innerHTML=stations.map((a,i)=>{
    const [x,y]=seatsXY[i];
    const isBusy=a&&busy.has(a.id);
    const label=a?`${a.name}，${seatName(a.seat)}，${isBusy?'工作中':'待命'}`:'空工位，创建 Agent';
    return `<button class="deskHit ${a?.id===selectedAgent?'chosen':''} ${!a?'vacant':''}" style="left:${x/384*100}%;top:${(y-16)/214*100}%"
      data-slot="${room*4+i}" aria-label="${esc(label)}" aria-pressed="${!!a&&a.id===selectedAgent}">
      <span class="nameplate"><i class="${isBusy?'working':''}"></i>${a?esc(a.name):'＋ 空工位'}${isBusy?'<small>工作中</small>':''}</span></button>`;
  }).join('');
  if(!selected){$('deskPeek').hidden=true;$('inspector').innerHTML='';return}
  const prof=profiles[selected.type], isSec=selected.id===secretary.id;
  const sessions=officeTasks.filter(t=>isSec||t.agent===selected.id);
  const current=sessions.filter(t=>activeOwner(t)===selected.id);
  const taskSummary=t=>live?t.current:isSec?'已提交解读 · '+stateNames[t.state]:
    t.state==='run'?route(t)[t.step]+' · '+t.step+'/'+route(t).length+' 步完成':stateNames[t.state];
  const peek=$('deskPeek');
  peek.hidden=peekAgent!==selected.id;
  if(!peek.hidden){
    const [x,y]=seatsXY[selected.seat%4];
    peek.style.left=(100*x/384)+'%';
    peek.style.bottom=(100*(214-y+18)/214)+'%';
    const latest=live&&((originItem?.agent===selected.id&&originItem)||[...sessions].sort((a,b)=>(b.updatedAt||'').localeCompare(a.updatedAt||''))[0]);
    const idle=latest?taskSummary(latest):isSec?'待命 · 等待新留言':sessions.some(t=>t.state==='wait')?'待命 · 等待任务获批':'待命 · 暂无执行步骤';
    peek.innerHTML=current.length?current.map(t=>{
      if(live){
        const time=t.updatedAt||t.log?.at(-1)?.time;
        return `<div><small>${esc(t.title)} ${time?esc(logTime(time)):''}</small><strong>${esc(t.current)}</strong></div>`;
      }
      const steps=route(t);
      return `<div><small>${esc(t.title)}</small><strong>第 ${t.step+1}/${steps.length} 步 · ${esc(steps[t.step])}</strong></div>`;
    }).join(''):`<div><small>${esc(latest?latest.title:selected.name)} ${live&&latest?.updatedAt?esc(logTime(latest.updatedAt)): ''}</small><strong>${esc(idle)}</strong></div>`;
  }
  const chips=values=>values.map(v=>`<span class="tag">${esc(v)}</span>`).join('');
  const seatOptions=Array.from({length:(lastRoom+1)*4-1},(_,n)=>n+1).map(i=>{
    const other=roster.find(a=>a.seat===i);
    return `<option value="${i}" ${selected.seat===i?'selected':''}>${seatName(i)}${other&&other.id!==selected.id?' · 与'+esc(other.name)+'互换':''}</option>`;
  }).join('');
  $('inspector').innerHTML=`<div class="profileHead"><div><small>${seatName(selected.seat)}　·　${live?esc(current[0]?.model||sessions[0]?.model||(isSec?'秘书':'待指派模型')):isSec?'ChatGPT':'ZCode / GLM'}</small><h2>${esc(selected.name)}</h2><p>${esc(selected.brief)}</p></div>
    ${isSec?'':`<div class="seatActions"><button class="secondary" data-edit-agent="${esc(selected.id)}">编辑 Agent</button><label class="moveSeat">调整工位<select id="moveSeat">${seatOptions}</select></label><button class="removeButton" data-remove-agent="${esc(selected.id)}">删除 Agent</button></div>`}</div>
    <div class="profileCols"><div><h3>工作配置</h3><p class="fieldLabel">技能</p><div class="tags">${chips(selected.skills??(isSec?prof.skills:[]))||'<span class="quiet">未配置</span>'}</div>
    ${isSec?'':`<p class="fieldLabel">默认模型</p><p>${esc((live?backendState?.defaults?.[selected.id]:selected.defaultProfile)||'派单时选择')}</p>`}<p class="fieldLabel">${live?'可用能力':'模拟工具'}</p><div class="tags">${chips(live&&!isSec?['文本交付','项目分支开发']:prof.tools)}</div></div>
    <div><h3>任务会话 <small>${sessions.length}</small></h3>
    ${sessions.length?sessions.slice().sort((a,b)=>Number(current.includes(b))-Number(current.includes(a))).map(t=>`<button class="sessionLink" data-session="${esc(t.id)}" ${t.flow?'data-flow="'+esc(t.flow)+'"':''}><span><strong>${esc(t.title)}</strong><small>${esc([taskSummary(t),t.project,t.branch].filter(Boolean).join(' · '))}</small></span><span>›</span></button>`).join(''):'<p class="quiet">尚未获指派任务</p>'}</div></div>`;
}
function stopTyping(){
  clearInterval(typingTimer);
  typingTimer=null;
}
function refreshMotion(){
  if(view==='office')renderOffice();
}
document.addEventListener('visibilitychange',refreshMotion);
reducedMotion.addEventListener('change',refreshMotion);
function drawRoom(stations,busy,selected,frame){
  const ctx=$('scene').getContext('2d');
  const rect=(x,y,w,h,c)=>{ctx.fillStyle=c;ctx.fillRect(x,y,w,h)};
  const poly=(pts,c)=>{ctx.fillStyle=c;ctx.beginPath();pts.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));ctx.closePath();ctx.fill()};
  function plant(x,y,scale=1){
    ctx.save();ctx.translate(x,y);ctx.scale(scale,scale);
    rect(-6,1,16,3,'#ac907e');rect(-6,-6,12,8,'#ab735e');rect(-7,-7,14,3,'#d29c79');rect(-1,-18,2,12,'#466958');
    poly([[0,-8],[-9,-13],[-10,-22],[-4,-21],[1,-14]],'#5f886d');
    poly([[0,-10],[1,-24],[6,-28],[8,-22],[5,-13]],'#779673');
    poly([[1,-8],[6,-17],[13,-19],[12,-13],[7,-9]],'#496e5d');
    rect(-7,-19,2,4,'#90aa82');ctx.restore();
  }
  function windowAt(x){
    rect(x+2,8,61,28,'#898384');rect(x,5,61,29,'#faf0d8');rect(x+3,8,55,22,'#a5cccf');
    rect(x+4,9,53,5,'#badadd');
    poly([[x+3,29],[x+15,18],[x+23,23],[x+35,15],[x+55,27],[x+58,30],[x+3,30]],'#93b6a6');
    rect(x+28,7,3,24,'#fff0d6');rect(x+2,18,56,2,'#f2e7cc');rect(x-2,32,65,3,'#ad8772');rect(x-2,31,65,2,'#edd7b2');
  }
  function shelf(x,y){
    rect(x+2,y+1,37,31,'#b49d88');rect(x,y,37,30,'#a47b61');rect(x+2,y+2,33,25,'#806857');
    ['#919cb2','#acd0c1','#dbbd94','#c69788','#e0c9a3','#94a0aa'].forEach((c,i)=>{const h=7+i%3*2;rect(x+3+i*5,y+14-h,4,h,c);rect(x+4+i*5,y+12,2,1,'#f1dfc7')});
    rect(x,y+14,37,2,'#cea481');rect(x+4,y+20,12,6,'#cec4b1');rect(x+6,y+22,5,1,'#948777');rect(x+20,y+17,3,10,'#78988c');rect(x+24,y+19,4,8,'#cca082');rect(x+29,y+18,3,9,'#d8b49d');
  }
  rect(0,0,384,214,'#decdb1');
  for(let y=45,row=0;y<214;y+=9,row++){
    rect(0,y,384,1,'#cbb79f');
    for(let x=(row%3)*15;x<384;x+=47){rect(x,y+1,1,8,'#d0bea4');rect(x+4,y+3,11,1,'#e5d6bd')}
  }
  rect(0,0,384,42,'#d9d9c9');rect(0,0,384,3,'#b7bdaf');rect(0,37,384,6,'#b89a80');rect(0,38,384,2,'#e5c9a5');
  windowAt(58);windowAt(220);shelf(149,8);plant(22,53,.9);plant(359,54,.95);
  rect(313,10,17,16,'#a88c73');rect(315,12,13,12,'#eee6cd');poly([[316,23],[320,17],[323,20],[326,16],[328,23]],'#89a394');
  rect(44,57,290,143,'#b6a995');rect(42,55,290,143,'#b8c5b2');rect(44,57,286,139,'#d2d9c4');rect(47,60,280,133,'#c3cdb8');
  for(let x=49;x<327;x+=7){rect(x,58,3,1,'#aab9a1');rect(x,194,3,1,'#acbba3')}
  rect(9,95,18,41,'#b7a594');rect(7,92,18,42,'#889e92');rect(7,94,4,38,'#95af9f');rect(12,95,11,16,'#b6c6ae');rect(12,113,11,16,'#b6c6ae');rect(6,91,20,4,'#9bb3a2');rect(6,131,20,4,'#8ba193');
  plant(359,180,1.1);shelf(8,176);
  stations.forEach((a,i)=>{
    const [x,y]=seatsXY[i], active=a&&busy.has(a.id);
    rect(x-39,y+9,84,6,'#aeb49e');
    rect(x-36,y,4,12,'#8a7567');rect(x+33,y,4,12,'#8a7567');
    rect(x-40,y-12,80,17,'#aa866d');rect(x-40,y-14,80,16,'#dcba8e');rect(x-39,y-13,78,2,'#efcf9d');rect(x-37,y,74,2,'#caa37d');
    rect(x-14,y-30,27,18,'#565d64');rect(x-12,y-28,23,14,active?'#98cbb9':'#adb9ca');
    rect(x-11,y-27,21,2,active?'#c2e3c8':'#ccd5df');rect(x-8,y-23,12,1,'#e5eee3');rect(x-8,y-20,7,1,'#e5eee3');
    rect(x-3,y-12,5,3,'#7a7f80');rect(x-7,y-9,13,2,'#777c7e');rect(x-9,y-6,18,3,'#aea99f');rect(x-8,y-6,16,1,'#eee6d6');
    rect(x+21,y-9,6,5,'#ede0c8');rect(x+22,y-9,4,1,'#937762');rect(x+27,y-8,2,2,'#cfb993');
    rect(x-31,y-7,10,6,'#a793a9');rect(x-30,y-8,10,5,'#d6c2d4');
    const palette=a?['secretary','writing','analysis','coding'].indexOf(a.type):0;
    const shirt=['#9987b8','#699e8a','#c4936e','#7c99b7'][palette],hair=['#584653','#624f49','#554e47','#564b41'][palette];
    rect(x-9,y+15,18,3,'#9fa593');
    if(active){
      const beat=(frame+i*2)%8;
      const left=[0,2,4,1,0,0,2,0][beat];
      const right=[3,0,0,2,4,1,0,2][beat];
      // The wider keyboard leaves each hand visible beside the head.
      rect(x-15,y-6,30,5,'#a29e99');rect(x-14,y-6,28,4,'#e7e4d8');
      for(let key=-12;key<=12;key+=4)rect(x+key,y-5,2,1,'#b4b3a9');
      function arm(side,reach){
        const handX=x+(side<0?-13:9);
        rect(handX,y+2-reach,5,9+reach,shirt);
        rect(handX,y-reach,5,4,'#e1b697');
        rect(handX+(side<0?2:0),y-2-reach,3,3,'#edc4a1');
      }
      arm(-1,left);arm(1,right);
      rect(x-8,y-17,4+beat,1,'#e5eee3');
      rect(x-3+beat,y-18,1,3,'#548574');
    }
    if(a){
      rect(x-8,y+5,17,14,shirt);rect(x-10,y+8,3,6,shirt);rect(x+8,y+8,3,6,shirt);
      rect(x-6,y-4,13,11,'#c89c7c');rect(x-7,y-7,13,8,hair);rect(x-5,y-9,9,3,hair);rect(x+5,y-5,3,6,hair);rect(x-6,y-2,2,4,'#a98168');
    }
    rect(x-9,y+14,19,6,'#777f80');rect(x-8,y+13,17,5,a?shirt:'#a8ada8');rect(x-1,y+20,3,4,'#6e7675');rect(x-6,y+23,13,2,'#7b8079');
    if(a?.id===selected){rect(x-43,y-15,2,8,'#7764a3');rect(x-43,y-16,10,2,'#7764a3');rect(x+41,y+1,2,8,'#7764a3');rect(x+33,y+8,10,2,'#7764a3')}
  });
}
let requestedSeat=null;
$('hire').onclick=()=>{$('newAgent').click()};
$('prevRoom').onclick=()=>{leaveLinkedSeat();room--;renderOffice()};
$('nextRoom').onclick=()=>{leaveLinkedSeat();room++;renderOffice()};
$('stations').onclick=e=>{
  const b=e.target.closest('[data-slot]');if(!b)return;
  const slot=Number(b.dataset.slot), a=officeRoster().find(a=>a.seat===slot);
  if(!a){$('newAgent').click();requestedSeat=slot;return}
  if(originTask&&a.id!==originTask.agent)leaveLinkedSeat();
  peekAgent=peekAgent===a.id?null:a.id;selectedAgent=a.id;renderOffice();
  $('stations').querySelector(`[data-slot="${slot}"]`).focus({preventScroll:true});
};
$('inspector').onchange=e=>{
  if(e.target.id!=='moveSeat')return;
  if(live&&(!backendState||mutationPending))return;
  const dest=Number(e.target.value), a=agents.find(a=>a.id===selectedAgent);
  if(!a||!Number.isInteger(dest)||dest<1)return;
  const occupant=agents.find(other=>other.seat===dest);
  if(occupant)occupant.seat=a.seat;
  a.seat=dest;room=Math.floor(dest/4);commit('工位安排已保存');
};
$('inspector').onclick=e=>{
  const edit=e.target.closest('[data-edit-agent]');
  if(edit){openAgentEdit(edit.dataset.editAgent);return}
  const remove=e.target.closest('[data-remove-agent]');
  if(remove){showRemove(remove.dataset.removeAgent);return}
  const b=e.target.closest('[data-session]');if(!b)return;
  if(b.dataset.flow){location.href='/studio.html#'+encodeURIComponent(b.dataset.flow)+'/'+encodeURIComponent(b.dataset.session);return}
  const t=tasks.find(t=>t.id===Number(b.dataset.session));if(!t)return;
  view=matches(t,'wait')?'wait':matches(t,'run')?'run':t.state==='done'?'done':'all';expanded=t.id;render();
  $('queue').querySelector(`[data-open="${expanded}"]`).focus();
};

$('office').addEventListener('keydown',e=>{
  if(e.key==='Escape'&&peekAgent){peekAgent=null;renderOffice();$('stations').querySelector('.chosen')?.focus({preventScroll:true})}
});

let removalId=null;
function showRemove(id){
  const agent=agents.find(a=>a.id===id);
  if(!agent)return;
  removalId=id;
  const running=[...tasks,...(backendState?.officeTasks||[])].filter(t=>activeOwner(t)===id);
  $('removeTitle').textContent='删除「'+agent.name+'」？';
  $('removeMessage').textContent=running.length?'正在执行「'+running.map(t=>t.title).join('」「')+'」。任务结束后可删除。':
    '删除后释放工位。历史任务和会话可以继续查看，待执行任务需重新指派。';
  $('confirmRemove').disabled=!!running.length;
  $('removeDialog').showModal();
}
$('cancelRemove').onclick=()=>$('removeDialog').close();
$('confirmRemove').onclick=async()=>{
  const id=removalId,agent=agents.find(a=>a.id===id);
  if(!agent)return;
  $('confirmRemove').disabled=true;
  try{
    if(live){
      await boardRequest('/api/agents/remove',{id});
      applyBoard(await boardRequest('/api/state'),true);
    }else{
      const records=tasks.filter(t=>t.agent===id);
      if(records.some(t=>activeOwner(t)===id))throw Error('该工位正在执行任务');
      archivedSessions[id]=structuredClone(records);
      archivedAgents.push({...agent,deletedAt:new Date().toISOString()});
      agents=agents.filter(a=>a.id!==id);
      commit('工位已释放');
    }
    $('removeDialog').close();
    $('hire').focus();toast('Agent 已删除，历史记录已保留');
  }catch(err){$('removeMessage').textContent=err.message;$('confirmRemove').disabled=false}
};
async function loadPast(){
  const id=$('pastSelect').value;
  $('pastRecords').textContent='读取记录中…';
  try{
    const records=live?(await boardRequest('/api/agents/history',{id})).records:(archivedSessions[id]||[]);
    if($('pastSelect').value!==id)return;
    $('pastRecords').innerHTML=records.length?records.map(t=>`<details><summary>${esc(t.title)}</summary>
      <p>${esc(t.current||stateNames[t.state]||'')}</p>
      ${[t.session,t.model||t.profile,t.branch,t.commit].filter(Boolean).map(v=>'<p class="quiet">'+esc(v)+'</p>').join('')}
      ${(t.runs||[]).map(r=>approvalDetails(r)).join('')}<ul class="log">${(t.log||[]).map(e=>'<li>'+esc(logTime(e.time))+' · '+esc(e.text)+'</li>').join('')}</ul>
      ${t.flow?`<a class="secondary" href="/studio.html#${encodeURIComponent(t.flow)}/${encodeURIComponent(t.id)}">打开项目留言</a>`:
        `<button class="secondary" data-past-task="${esc(t.id)}">打开原任务</button>`}</details>`).join(''):'这个 Agent 没有关联的任务记录。';
  }catch(err){$('pastRecords').textContent=err.message}
}
$('pastAgents').onclick=()=>{
  $('pastSelect').innerHTML=[...archivedAgents].reverse().map(a=>`<option value="${esc(a.id)}">${esc(a.name)} · ${esc(a.deletedAt.slice(0,10))}</option>`).join('');
  $('historyDialog').showModal();loadPast();
};
$('pastSelect').onchange=loadPast;
$('closePast').onclick=()=>$('historyDialog').close();
$('pastRecords').onclick=e=>{
  const b=e.target.closest('[data-past-task]');if(!b)return;
  $('historyDialog').close();expanded=Number(b.dataset.pastTask);view='all';render();
  $('queue').querySelector(`[data-open="${expanded}"]`)?.focus();
};
