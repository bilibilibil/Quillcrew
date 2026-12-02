// Both task views use the immutable role stored with the approval.
function approvalDetails(run,label='审批时的 Agent 配置'){
  if(!run?.role)return '';
  const role=run.role;
  const preferred=Object.hasOwn(role,'defaultProfile')?(role.defaultProfile||'派单时选择'):'当时未记录';
  const items=[['执行人',role.name],['职责',role.brief],['技能',(role.skills||[]).join('、')||'无已配置技能'],
               ['当时的默认模型',preferred],['本次执行连接',run.profile]];
  return '<details class="approvalConfig"><summary>'+esc(label)+'</summary>'+
    items.filter(([,v])=>v).map(([k,v])=>'<p>'+esc(k)+' · '+esc(v)+'</p>').join('')+'</details>';
}
