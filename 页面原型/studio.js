'use strict';
const $=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const labels={planning:'秘书解读中',plan_error:'秘书待重试',draft:'待审批',run:'开发中',review:'待审 Diff',error:'执行失败',committed:'已提交',testing:'联调中',tested:'待验收',failed:'联调失败',done:'已验收'};
let data,selected=location.hash.slice(1).split('/')[0],editing,items,reviewing,signature='',busy=false,key=null;
const opt=(id,label,value)=>'<option value="'+esc(id)+'" '+(id===value?'selected':'')+'>'+esc(label)+'</option>';
const button=(op,label,id='',primary=false)=>'<button data-op="'+op+'" data-id="'+esc(id)+'" class="'+(primary?'primary':'')+'">'+label+'</button>';
const current=()=>data?.flows.find(f=>f.id===selected);
const modelOptions=value=>data.profiles.filter(p=>!data.disabled?.includes(p.plugin)||p.id===value).map(p=>opt(p.id,p.name,value)).join('');
function notice(s){$('notice').textContent=s;$('notice').hidden=false;clearTimeout(notice.t);notice.t=setTimeout(()=>$('notice').hidden=true,6000)}
async function api(op,body={}){const r=await fetch('/api/studio',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op,...body})});const d=await r.json();if(!r.ok)throw Error(d.error);return d}
function fold(label,html,open=false){
 return '<details class="fold"'+(open?' open':'')+'><summary>'+esc(label)+'</summary>'+html+'</details>';
}
function log(record){
 const entries=record.log||[];
 if(!entries.length)return '';
 return fold('事件记录 · '+entries.length, '<ol class="events">'+entries.map(e=>
   '<li><time>'+esc(e.time.slice(11,19))+'</time><span>'+esc(e.text)+'</span></li>').join('')+'</ol>');
}
function badge(state){
 return '<span class="badge state-'+esc(state)+'">'+esc(labels[state]||state)+'</span>';
}
function metadata(pairs){
 return '<dl class="metadata">'+pairs.filter(([,v])=>v).map(([k,v])=>
   '<dt>'+esc(k)+'</dt><dd>'+esc(v)+'</dd>').join('')+'</dl>';
}
function actions(buttons){
 return buttons?'<div class="actions">'+buttons+'</div>':'';
}
function taskCard(f,i){
 const role=data.agents.find(a=>a.id===i.agent),past=data.archivedAgents.find(a=>a.id===i.agent);
 const name=((i.state!=='draft'&&i.approval?.role?.name)||role?.name||past?.name||'待指派')+(past?'（已删除）':'');
 const origin=new URLSearchParams({view:'office',agent:i.agent,flow:f.id,task:i.id});
 const assignee=role
   ? '<a class="assigneeLink" href="/?'+esc(origin.toString())+'" aria-label="'+esc('查看'+role.name+'的工位')+'">'+esc(name)+icon('panel')+'</a>'
   : '<strong>'+esc(name)+'</strong>';
 let buttons='';
 if(f.state==='draft'&&i.state==='draft'&&role&&i.profile)buttons+=button('approve','批准开发',i.id,true);
 if(['review','committed'].includes(i.state))buttons+=button('diff','审 Diff',i.id,i.state==='review');
 if(['draft','tested','failed'].includes(f.state)&&['review','error','committed'].includes(i.state))buttons+=button('revise','退回返工',i.id);
 const previous=(i.history||[]).map(h=>metadata([['分支',h.branch],['提交',h.commit],['会话',h.session]])+approvalDetails(h.approval)).join('');
 const issues=(f.conflicts||[]).filter(issue=>issue.items.includes(i.id));
 const warnings=issues.length?'<aside class="contractWarnings"><b>审批前核对接口冲突</b>'+issues.map(issue=>'<p>'+esc(issue.interface)+' · '+esc(issue.detail)+'</p>').join('')+'</aside>':'';
 const agreements=(i.interfaces||[]).map(spec=>'<p>'+esc(interfaceSummary(spec))+'</p>').join('');
 const info=metadata([['额度回报',i.quota?(i.quota.status==='exhausted'?'提供方报告额度不足':'提供方报告请求受限')+' · '+i.quota.at:''],['依赖',i.depends.map(d=>f.items.find(j=>j.id===d)?.title).filter(Boolean).join('、')],
   ['分支',i.branch],['提交',i.commit],['工作区',i.work],['会话',i.session]]);
 return '<section class="card taskCard" tabindex="-1" id="item-'+esc(i.id)+'"><div class="heading"><h3>'+esc(i.title)+'</h3>'+badge(i.state)+'</div>'+
   '<div class="assignment">'+icon('user')+assignee+'<span>'+esc(i.profile||'待选模型')+'</span></div>'+
   '<p class="goal">'+esc(i.goal)+'</p><p class="activity">'+esc(i.current||'等待手动确认')+'</p>'+
   metadata([['可修改',(i.writePaths||[i.scope]).join('、')],['只读参考',(i.readOnly||[]).join('、')||'无']])+warnings+
   (agreements?fold('接口约定',agreements):'<small>未声明接口约定</small>')+fold('执行详情',info+(i.state!=='draft'?approvalDetails(i.approval):'')+log(i)+(previous?fold('以往尝试',previous):''))+
   actions(buttons)+'</section>';
}
function projectCard(f){
 const p=f.project;
 const plan=f.reason?fold(f.priority+' · 拆分建议','<p>'+esc(f.reason)+'</p><p>'+esc(f.contract)+'</p>'+
   (f.suggestion?fold('秘书原始建议','<p>'+esc(f.suggestion.contract)+'</p><ul>'+f.suggestion.items.map(i=>'<li>'+esc(i.title)+' · '+esc(i.goal)+'</li>').join('')+'</ul>'):''),f.state==='draft'):'';
 let buttons='';
 if(f.state==='plan_error')buttons+=button('retry_plan','用所选秘书重试');
 if(f.state==='draft'){
   buttons+=button('edit','拆分与手动指派','',true);
   if(f.items.every(i=>i.state==='draft'))buttons+=button('replan','用所选秘书重新解读');
 }
 const source=metadata([['本地路径',p.path],['基线',p.branch+' @ '+p.base],['秘书',f.secretary]])+
    (p.recent?fold('近期提交','<pre>'+esc(p.recent)+'</pre>'):'')+(p.dirty?fold('基线登记时的未提交修改','<pre>'+esc(p.dirty)+'</pre>',true):'');
 return '<article class="projectCard"><div class="projectIdentity"><span class="tile">'+icon('folder')+'</span><div><h2>'+esc(p.path.split('/').pop())+
   '</h2><small>'+esc(p.branch)+' · '+esc(p.base.slice(0,8))+'</small></div>'+badge(f.state)+'</div>'+
   '<p class="latest">'+esc(f.current)+'</p>'+
   '<details class="request fold"><summary><b>原始留言</b><span>'+esc(f.raw)+'</span></summary><blockquote>'+esc(f.raw)+'</blockquote></details>'+
   fold('仓库与执行记录',source+log(f))+plan+actions(buttons)+'</article>';
}
function integration(f){
 if(!f.items.length)return '';
 let buttons='';
 if(['draft','failed'].includes(f.state)&&f.items.every(i=>i.state==='committed'))buttons+=button('test','运行联调','',true);
 if(['tested','done'].includes(f.state))buttons+=button('diff','审联调 Diff','',f.state==='tested');
 return '<section class="integrate"><div class="heading">'+icon('check')+'<h3>联调验收</h3></div>'+
   metadata([['验收命令',f.project.test.join(' ')]])+
   (f.integration?fold('联调工作区',metadata([['分支',f.integrationBranch],['目录',f.integration],['提交',f.head]])):'')+
   (f.output?fold('测试输出','<pre>'+esc(f.output)+'</pre>',f.state==='failed'):'')+actions(buttons)+'</section>';
}
function disclosureState(container){
 const nodes=new Map();
 for(const el of container.querySelectorAll('details')){
   const owner=el.closest('.taskCard,.projectCard,.integrate');
   const base=(owner?.id||owner?.className||'')+'/'+el.firstElementChild.textContent.replace(/ · \d+$/,'');
   let key=base,number=1;
   while(nodes.has(key))key=base+'/'+number++;
   nodes.set(key,el);
 }
 return nodes;
}
function render(){
 const f=current(),host=$('flow');
 $('empty').hidden=!!f;
 $('studioCounts').textContent=data.projects.length+' 个本地项目 · '+data.flows.length+' 条项目留言';
 $('history').innerHTML=data.flows.map(x=>'<button data-flow="'+esc(x.id)+'" aria-current="'+(f?.id===x.id)+'" title="'+esc(x.raw)+'"><strong>'+
   esc(x.project.path.split('/').pop())+'</strong><span>'+esc(x.raw)+'</span></button>').join('');
 $('flowPicker').hidden=data.flows.length<2;
 $('flowPicker').innerHTML=data.flows.map(x=>opt(x.id,x.project.path.split('/').pop()+' · '+x.raw.slice(0,42),selected)).join('');
 if(!f){host.replaceChildren();host.dataset.flow='';return}
 const previous=host.dataset.flow===f.id?disclosureState(host):new Map();
 host.dataset.flow=f.id;
 host.innerHTML=projectCard(f)+(f.items.length?'<h2 class="subTitle">子任务 <span>'+f.items.length+'</span></h2><div class="taskGrid">'+
   f.items.map(i=>taskCard(f,i)).join('')+'</div>':'')+integration(f);
 const [flowId,taskId]=location.hash.slice(1).split('/');
 if(flowId===f.id&&taskId)document.getElementById('item-'+taskId)?.classList.add('linkedCard');
 for(const [k,el] of disclosureState(host))if(previous.has(k))el.open=previous.get(k).open;
}
function composerState(){
 const select=$('secretary'),name=select.selectedOptions[0]?.textContent||'';
 select.title=name;
 const canvas=composerState.measure??=document.createElement('canvas').getContext('2d');
 const style=getComputedStyle(select);
 canvas.font=style.fontWeight+' '+style.fontSize+' '+style.fontFamily;
 const clipped=canvas.measureText(name).width>select.clientWidth-38;
 $('fullModel').textContent=name;$('fullModel').hidden=!name||!clipped;
 $('default').disabled=!select.value||select.value===data?.default;
 $('default').textContent=select.value&&select.value===data?.default?'默认秘书':'设为默认秘书';
 $('send').disabled=!$('message').value.trim()||!$('project').value||!select.value||busy;
}
async function refresh(force=false){
 const next=await api('state');const sig=JSON.stringify(next);if(!force&&signature===sig)return;
 const first=!data,oldProject=$('project').value,oldSec=$('secretary').value;
 data=next;signature=sig;if(!data.flows.some(f=>f.id===selected))selected=data.flows[0]?.id||'';
 $('project').innerHTML=data.projects.map(p=>opt(p.id,p.path.split('/').pop(),oldProject)).join('');
 $('secretary').innerHTML=modelOptions(first?data.default:oldSec);composerState();render();if(first)await followTaskLink();
}
async function act(fn){if(busy)return;busy=true;try{await fn();await refresh(true)}catch(e){notice(e.message);const dialog=document.querySelector('dialog[open]');if(dialog){let p=dialog.querySelector('.feedback');if(!p){p=document.createElement('p');p.className='feedback';dialog.append(p)}p.textContent=e.message}}finally{busy=false;composerState()}}
function show(id){$(id).querySelector('.feedback')?.remove();$(id).showModal()}
function choose(id){selected=id;history.replaceState(null,'','#'+id);render()}
async function followTaskLink(){
 const [flowId,taskId,action]=location.hash.slice(1).split('/');
 if(!taskId)return;
 if(flowId!==current()?.id){notice('找不到对应的项目留言');return}
 if(taskId==='integration'){document.querySelector('.integrate')?.scrollIntoView({block:'center'});return}
 const item=current().items.find(i=>i.id===taskId);
 if(!item){notice('这张子任务卡已移除');return}
 const card=document.getElementById('item-'+taskId);
 card.focus({preventScroll:true});card.scrollIntoView({block:'center'});
 if(action==='diff'){
   if(['review','committed'].includes(item.state)){
     const link=location.hash;
     try{await openDiff(current(),taskId,link)}catch(error){notice(error.message)}
   }else notice('该子任务当前没有可审阅的 Diff');
 }
}
window.addEventListener('hashchange',async()=>{
 if(!data)return;
 if($('review').open)$('review').close();
 const flowId=location.hash.slice(1).split('/')[0];
 if(!data.flows.some(f=>f.id===flowId)){notice('找不到对应的项目留言');return}
 selected=flowId;render();await followTaskLink();
});
$('history').onclick=e=>{const el=e.target.closest('[data-flow]');if(el)choose(el.dataset.flow)};
$('register').onclick=()=>show('projectDialog');
$('projectForm').onsubmit=e=>{e.preventDefault();act(async()=>{const r=await api('project',{path:$('path').value,test:$('test').value});await refresh(true);$('project').value=r.id;$('projectDialog').close()})};
$('send').onclick=()=>act(async()=>{const raw=$('message').value.trim();if(!raw||!$('project').value)throw Error('请选择项目并填写留言');key=key||crypto.randomUUID();const r=await api('new',{key,raw,project:$('project').value,secretary:$('secretary').value});selected=r.id;history.replaceState(null,'','#'+r.id);key=null;$('message').value=''});
$('message').oninput=()=>{key=null;composerState()};
$('secretary').onchange=composerState;
$('project').onchange=composerState;
$('flowPicker').onchange=e=>choose(e.target.value);
new ResizeObserver(composerState).observe($('secretary'));
$('default').onclick=()=>act(async()=>{await api('default',{secretary:$('secretary').value});notice('已保存默认秘书')});
document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>b.closest('dialog').close());
function fieldPairs(fields){
 return Object.entries(fields||{}).map(([key,type])=>key+':'+type).join(', ');
}
function interfaceSummary(s){
 return [s.role==='consume'?'调用':'提供',s.key,s.method+' '+s.path,String(s.status),
   fieldPairs(s.fields),s.errors?.length?'错误 '+s.errors.join(', '):''].filter(Boolean).join(' · ');
}
function interfaceEditor(s,index){
 const input=(key,label,value)=>`<label>${label}<input data-spec="${key}" value="${esc(value)}"></label>`;
 return `<div class="interfaceEditor" data-interface="${index}"><div class="row">
   ${input('key','接口名称',s.key)}<label>此任务<select data-spec="role">${opt('consume','调用接口',s.role)}${opt('provide','提供接口',s.role)}</select></label></div>
   <div class="row">${input('method','请求方法',s.method)}${input('path','接口路径',s.path)}</div>
   ${input('fields','响应字段（字段名:类型，逗号分隔）',fieldPairs(s.fields))}
   <div class="row">${input('status','成功状态码',s.status)}${input('errors','错误状态码（逗号分隔）',(s.errors||[]).join(', '))}</div>
   <button type="button" data-drop-interface="${index}">移除此接口</button></div>`;
}
const lines=value=>value.split('\n').map(v=>v.trim()).filter(Boolean);
const commaList=value=>value.split(/[,，]/).map(v=>v.trim()).filter(Boolean);
function readInterface(el){
 const field=key=>el.querySelector('[data-spec="'+key+'"]').value.trim();
 const pairs=commaList(field('fields')).map(pair=>pair.split(/[:：]/).map(v=>v.trim()));
 if(pairs.some(pair=>pair.length!==2||!pair[0]||!pair[1])||new Set(pairs.map(pair=>pair[0])).size!==pairs.length){
   throw Error('响应字段请按「名称:类型」填写，每个字段只填写一次');
 }
 const fields=Object.fromEntries(pairs);
 return {key:field('key'),role:field('role'),method:field('method'),path:field('path'),status:Number(field('status')),
   errors:commaList(field('errors')).map(Number),fields};
}
function drawRows(){ $('rows').innerHTML=items.map((i,n)=>'<fieldset class="card" data-row="'+n+'" '+(i.state!=='draft'?'disabled':'')+'><legend>子任务 '+(n+1)+'</legend><label>交付物<input data-field="title" value="'+esc(i.title)+'"></label><label>工作说明与验收条件<textarea data-field="goal">'+esc(i.goal)+'</textarea></label><label>可修改文件或目录（每行一项）<textarea data-field="scope">'+esc((i.writePaths||[i.scope]).join('\n'))+'</textarea></label><label>只读参考文件（每行一项）<textarea data-field="readOnly">'+esc((i.readOnly||[]).join('\n'))+'</textarea></label><h3>接口约定</h3>'+(i.interfaces||[]).map(interfaceEditor).join('')+'<button type="button" data-add-interface>添加接口</button><div class="row"><label>指派工位<select data-field="agent">'+opt('','待指派',i.agent)+(i.state!=='draft'&&i.agent&&!data.agents.some(a=>a.id===i.agent)?opt(i.agent,(i.approval?.role?.name||'原执行人')+'（已删除）',i.agent):'')+data.agents.map(a=>opt(a.id,a.name,i.agent)).join('')+'</select></label><label>执行连接与模型<select data-field="profile">'+opt('','选择模型',i.profile)+modelOptions(i.profile)+'</select></label></div><p>依赖上游 '+items.filter(j=>j.id!==i.id).map(j=>'<label class="check"><input type="checkbox" data-dep="'+esc(j.id)+'" '+(i.depends.includes(j.id)?'checked':'')+'>'+esc(j.title)+'</label>').join('')+'</p><button data-remove="'+n+'">移除此项</button></fieldset>').join('')}
function capture(){document.querySelectorAll('[data-row]').forEach(row=>{const item=items[+row.dataset.row];row.querySelectorAll('[data-field]').forEach(el=>item[el.dataset.field]=el.value);item.writePaths=lines(item.scope);item.scope=item.writePaths[0]||'';item.readOnly=lines(item.readOnly);item.interfaces=[...row.querySelectorAll('[data-interface]')].map(readInterface);item.depends=[...row.querySelectorAll('[data-dep]:checked')].map(el=>el.dataset.dep)})}
function captureDraft(){try{capture();return true}catch(error){notice(error.message);return false}}
$('add').onclick=()=>{if(!captureDraft())return;items.push({id:crypto.randomUUID(),title:'新子任务',scope:'',goal:'',state:'draft',agent:'',profile:'',depends:[]});drawRows()};
$('rows').onclick=e=>{
 const button=e.target.closest('[data-add-interface],[data-drop-interface]');
 if(button){
   if(!captureDraft())return;
   const specs=items[Number(button.closest('[data-row]').dataset.row)].interfaces;
   if(button.hasAttribute('data-add-interface'))specs.push({role:'consume',key:'',method:'GET',path:'/',status:200,fields:{},errors:[]});
   else specs.splice(Number(button.dataset.dropInterface),1);
   drawRows();return;
 }
 if(e.target.dataset.remove===undefined||!captureDraft())return;const [old]=items.splice(+e.target.dataset.remove,1);items.forEach(i=>i.depends=i.depends.filter(id=>id!==old.id));drawRows()};
$('save').onclick=()=>act(async()=>{capture();await api('edit',{...editing,items,contract:$('contract').value});$('editor').close()});
$('flow').onclick=e=>{const b=e.target.closest('[data-op]');if(!b)return;const f=current(),op=b.dataset.op,cid=b.dataset.id,body={id:f.id,version:f.version,child:cid};
 if(op==='approve'){
   const issues=(f.conflicts||[]).filter(issue=>issue.items.includes(cid));
   if(issues.length){
     if(!window.confirm('当前接口约定有差异。确认仍按此版本批准？\n'+issues.map(c=>c.interface+' · '+c.detail).join('\n')))return;
     body.acceptConflicts=issues;
   }
 }
 if(op==='edit'){editing=body;items=structuredClone(f.items);$('contract').value=f.contract;$('contract').disabled=f.items.some(i=>i.state!=='draft');drawRows();show('editor');return}
 act(async()=>{if(op==='diff')await openDiff(f,cid);else await api(op,['retry_plan','replan'].includes(op)?{...body,secretary:$('secretary').value}:body)});
};
let noteRow=null;
async function openDiff(f,cid,link,selection){
 const item=f.items.find(i=>i.id===cid);
 const prior=(item?.history||[]).filter(r=>r.start&&(r.tree||r.commit));
 const options=[];
 if(item){
   for(const r of [...prior,item]){
     if(options.length)options.push([r.attempt+'/changes','第 '+r.attempt+' 轮 · 与上次交付比较']);
     options.push([r.attempt+'/full','第 '+r.attempt+' 轮 · 完整改动']);
   }
 }
 const value=selection||(item?item.attempt+(prior.length?'/changes':'/full'):'');
 const [round,mode]=value.split('/');
 const body={id:f.id,child:cid,version:f.version};
 if(item)Object.assign(body,{attempt:Number(round),mode});
 const result=await api('diff',body);
 if(current()?.id!==f.id||(link&&location.hash!==link))return;
 const active=!!item&&item.state==='review'&&body.attempt===item.attempt;
 const notes=item?.notes||[];
 reviewing={...body,digest:result.digest,anchors:result.anchors};
 noteRow=null;
 $('noteForm').hidden=true;
 $('noteText').value='';
 $('roundField').hidden=!item;
 $('reviewRound').innerHTML=options.map(([key,title])=>opt(key,title,value)).join('');
 $('patch').innerHTML=result.diff.split('\n').map((text,index)=>{
   const anchor=result.anchors?.[index];
   const label=anchor?(anchor.side==='old'?'−':'+')+anchor.line:'';
   const control=active&&anchor?`<button class="lineNote" type="button" data-line="${index}" title="批注此行" aria-label="${esc(anchor.path)} ${label} 行，添加批注">${label}</button>`:'';
   const inline=notes.filter(n=>n.digest===result.digest&&n.attempt===body.attempt&&n.row===index)
     .map(n=>'<small class="inlineNote">'+esc(n.text)+'</small>').join('');
   return '<span class="diffLine '+(text.startsWith('+')?'plus':text.startsWith('-')?'minus':'')+'">'+control+esc(text)+inline+'</span>';
 }).join('')||'两轮之间没有变动';
 if(!result.diff)$('patch').textContent='两轮之间没有变动';
 $('reviewNotes').innerHTML=notes.length?'<h3>审阅批注</h3>'+notes.map(n=>{
   const state=n.resolvedIn?'第 '+n.resolvedIn+' 轮已确认':'待处理';
   const resolve=active&&!n.resolvedIn?`<button data-resolve="${esc(n.id)}">${n.attempt===item.attempt?'关闭这条批注':'确认已修复'}</button>`:'';
   return `<article><small>第 ${n.attempt} 轮 · ${esc(n.path)} · ${n.side==='old'?'旧':'新'}行 ${n.line} · ${state}</small><p>${esc(n.text)}</p>${resolve}</article>`;
 }).join(''):'';
 $('diffTitle').textContent=item?item.title:'联调变更 → '+f.project.branch;
 $('confirm').textContent=cid?'确认本地提交':'验收并合并到 '+f.project.branch;
 $('confirm').hidden=cid?!active:f.state!=='tested';
 $('confirm').disabled=active&&notes.some(n=>!n.resolvedIn);
 $('reviseReview').hidden=!active;
 if(!$('review').open)show('review');
}
function reviewRequest(){
 const {id,child,version,attempt,mode,digest}=reviewing;
 return {id,child,version,attempt,mode,digest};
}
async function reloadReview(){
 const selection=$('reviewRound').value;
 await refresh(true);
 await openDiff(current(),reviewing.child,null,selection);
}
$('reviewRound').onchange=()=>act(()=>openDiff(current(),reviewing.child,null,$('reviewRound').value));
$('patch').onclick=e=>{
 const line=e.target.closest('[data-line]');
 if(!line)return;
 noteRow=Number(line.dataset.line);
 const anchor=reviewing.anchors[noteRow];
 $('noteAnchor').textContent=anchor.path+' · '+(anchor.side==='old'?'旧':'新')+'行 '+anchor.line;
 $('noteForm').hidden=false;$('noteText').focus();
};
$('noteForm').onsubmit=e=>{
 e.preventDefault();
 act(async()=>{await api('note',{...reviewRequest(),row:noteRow,text:$('noteText').value});await reloadReview()});
};
$('reviewNotes').onclick=e=>{
 const note=e.target.closest('[data-resolve]');
 if(note)act(async()=>{await api('resolve_note',{...reviewRequest(),note:note.dataset.resolve});await reloadReview()});
};
$('reviseReview').onclick=()=>act(async()=>{await api('revise',reviewRequest());$('review').close()});
$('review').addEventListener('close',()=>{
 const [fid,cid,action]=location.hash.slice(1).split('/');
 if(action==='diff'&&fid===reviewing?.id&&cid===reviewing?.child){
   history.replaceState(null,'','#'+fid+'/'+cid);
   document.getElementById('item-'+cid)?.focus({preventScroll:true});
 }
});
$('confirm').onclick=()=>act(async()=>{await api(reviewing.child?'commit':'merge',reviewRequest());$('review').close()});
(async function poll(){try{if(!busy)await refresh()}catch(e){notice(e.message)}finally{setTimeout(poll,1100)}})();

function drawProbes(){
 const select=$('probeProfile'),saved=select.value;
 select.innerHTML=modelOptions(saved);
 const model=data.profiles.find(p=>p.id===select.value);
 const plugin=data.harnesses.find(p=>p.id===model?.plugin);
 $('probeCaps').textContent=plugin?harnessManager.describe(plugin):'暂无连接';
 $('probeButton').disabled=!plugin||plugin.capabilities.connectionTest==='none';
 $('probeResult').textContent='';
}
$('probeProfile').onchange=drawProbes;
$('probeButton').onclick=async()=>{
 const select=$('probeProfile'),btn=$('probeButton');
 btn.disabled=true;select.disabled=true;
 const id=select.value;
 $('probeResult').textContent='正在测试…';
 try{
   const reply=await api('probe',{profile:id});
   if(select.value===id)$('probeResult').textContent=(reply.ok?'通过':'失败')+' · '+reply.message;
 }catch(error){$('probeResult').textContent=error.message}
 finally{select.disabled=false;btn.disabled=false}
};
let previousConnections;
$('connections').onclick=()=>{
 previousConnections={previousDefaults:structuredClone(data.defaults),previousDisabled:[...data.disabled]};
 drawProbes();
 const plugins=data.harnesses.map(p=>p.id);
 $('channels').innerHTML=plugins.map(p=>'<label class="check"><input type="checkbox" data-channel="'+esc(p)+'" '+(!data.disabled?.includes(p)?'checked':'')+'>'+esc(p)+'</label>').join('');
 $('preferences').innerHTML=data.agents.map(a=>'<label>'+esc(a.name)+'<select data-pref="'+esc(a.id)+'">'+opt('','派单时选择',data.defaults?.[a.id])+modelOptions(data.defaults?.[a.id])+'</select></label>').join('');
 show('connectionDialog');
 $('deepseekConfig').hidden=!plugins.includes('deepseek');
 if(plugins.includes('deepseek'))deepseekAction('deepseek_status')
};
$('saveConnections').onclick=()=>act(async()=>{
 const disabled=[...document.querySelectorAll('[data-channel]:not(:checked)')].map(el=>el.dataset.channel);
 const defaults=Object.fromEntries([...document.querySelectorAll('[data-pref]')].map(el=>[el.dataset.pref,el.value]));
 await api('connections',{disabled,defaults,...previousConnections});$('connectionDialog').close()
});
$('rows').onchange=e=>{
 if(e.target.dataset.field==='agent'){
   const preferred=data.defaults?.[e.target.value];
   const select=e.target.closest('[data-row]').querySelector('[data-field="profile"]');
   select.value=preferred&&[...select.options].some(o=>o.value===preferred)?preferred:''
 }
};

async function deepseekAction(op){
 const input=$('deepseekKey'), result=$('deepseekResult');
 if(op==='deepseek_test' && input.value){result.textContent='请先保存输入的密钥，再测试连接。';return}
 if(op==='deepseek_save' && !input.value.trim()){result.textContent='请输入要保存的 API Key。';return}
 const controls=['saveDeepseek','clearDeepseek','testDeepseek'].map($);
 controls.forEach(b=>b.disabled=true);
 result.textContent=op==='deepseek_test'?'正在请求 DeepSeek 模型回执…':'正在读取连接设置…';
 try {
   const state=await api(op,op==='deepseek_save'?{key:input.value.trim()}:{});
   if(op==='deepseek_save')input.value='';
   $('credentialSource').textContent='当前凭据来源 · '+state.source;
   $('clearDeepseek').hidden=!state.saved;
   result.textContent=state.check?'上次测试 · '+state.check.at+' · '+(state.check.ok?'已连接':'未通过')+' · '+state.check.message:
       (op==='deepseek_save'?'密钥已保存，请测试连接。':op==='deepseek_clear'?'已移除专用密钥，可测试 Harness 当前配置。':'尚未测试当前配置。');
 } catch(error){result.textContent=error.message}
 finally{controls.forEach(b=>b.disabled=false)}
}
$('saveDeepseek').onclick=()=>deepseekAction('deepseek_save');
$('testDeepseek').onclick=()=>deepseekAction('deepseek_test');
$('clearDeepseek').onclick=()=>deepseekAction('deepseek_clear');
$('connectionDialog').addEventListener('close',()=>{$('deepseekKey').value=''});

$('manageHarness').onclick=()=>harnessManager.open(async()=>{
 await refresh(true);drawProbes();
 for(const p of data.harnesses){
   if([...$('channels').querySelectorAll('[data-channel]')].some(el=>el.dataset.channel===p.id))continue;
   const label=document.createElement('label');label.className='check';
   const checkbox=document.createElement('input');checkbox.type='checkbox';checkbox.dataset.channel=p.id;
   checkbox.checked=!data.disabled.includes(p.id);label.append(checkbox,p.name);$('channels').append(label);
 }
 for(const select of $('preferences').querySelectorAll('select')){
   for(const p of data.profiles.filter(p=>!data.disabled.includes(p.plugin))){
     if(![...select.options].some(o=>o.value===p.id))select.add(new Option(p.name,p.id));
   }
 }
});
