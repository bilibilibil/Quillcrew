// Both task views use the immutable role stored with the approval.
function approvalDetails(run,label='审批时的 Agent 配置'){
  if(!run?.role)return '';
  const role=run.role;
  const preferred=Object.hasOwn(role,'defaultProfile')?(role.defaultProfile||'派单时选择'):'当时未记录';
  const items=[['执行人',role.name],['职责',role.brief],['技能',(role.skills||[]).join('、')||'无已配置技能'],
               ['当时的默认模型',preferred],['本次执行连接',run.profile]];
  if(run.scope){
    items.push(['可修改',(run.writePaths||[run.scope]).join('、')],['只读参考',run.readOnly?(run.readOnly.join('、')||'无'):'当时未记录']);
    for(const spec of run.interfaces||[]){
      const fields=Object.entries(spec.fields).map(([k,v])=>k+':'+v).join(', ');
      items.push(['接口快照',[spec.role==='consume'?'调用':'提供',spec.key,spec.method+' '+spec.path,
        spec.status,fields,spec.errors?.length?'错误 '+spec.errors.join(', '):''].filter(Boolean).join(' · ')]);
    }
    for(const issue of run.acceptedConflicts||[])items.push(['审批时确认的接口差异',issue.interface+' · '+issue.detail]);
  }
  return '<details class="approvalConfig"><summary>'+esc(label)+'</summary>'+
    items.filter(([,v])=>v).map(([k,v])=>'<p>'+esc(k)+' · '+esc(v)+'</p>').join('')+'</details>';
}
