// Shared by the office and project settings. A package is installed only on explicit submission.
const harnessManager=(()=>{
  const dialog=document.createElement('dialog');
  dialog.setAttribute('aria-labelledby','harnessManagerTitle');
  dialog.innerHTML=`<h2 id="harnessManagerTitle">Harness 插件与模型</h2>
    <label>本地插件包（ZIP）<input id="harnessPackage" type="file" accept=".zip,application/zip"></label>
    <p class="quiet">选择包含 plugin.json 和 Python 入口的受信任适配器包。插件执行任务时使用当前本机账户权限。</p>
    <button type="button" class="secondary" id="installHarness">安装插件</button>
    <hr><form id="addHarnessModel"><label>Harness 插件<select id="modelHarness" required></select></label>
    <p id="manifestCaps"></p><label>模型 ID<input id="customModelId" maxlength="120" required autocomplete="off" placeholder="输入供应商提供的完整模型 ID"></label>
    <p class="quiet">模型由所选插件调用，实际可用范围取决于该插件的账户和服务商。</p>
    <div class="actions"><button type="submit" class="primary">添加模型</button></div></form>
    <p role="status" id="harnessFeedback"></p><div class="actions"><button type="button" id="closeHarness">完成</button></div>`;
  document.body.append(dialog);
  const field=id=>dialog.querySelector('#'+id);
  let callback,choice='',pending=false;
  async function request(path,body,type='application/json'){
    const response=await fetch(path,{method:'POST',headers:{'Content-Type':type},body:type==='application/json'?JSON.stringify(body):body});
    const data=await response.json();
    if(!response.ok)throw Error(data.error||'请求失败');
    return data;
  }
  function describe(plugin){
    if(!plugin.declared)return '旧版插件未声明连接测试、取消、续接和额度回报能力';
    const c=plugin.capabilities;
    const mode={none:'不支持',session:'适配器握手',receipt:'模型回执（消耗调用额度）'}[c.connectionTest];
    return ['连接测试 · '+mode,'取消 · '+(c.cancel?'已声明':'不支持'),'续接 · '+(c.resume?'已声明':'不支持'),
            '额度回报 · '+(c.quotaReport?'已声明':'不支持')].join('　');
  }
  async function loadPlugins(preferred){
    const data=await request('/api/studio',{op:'harnesses'});
    const select=field('modelHarness');
    select.replaceChildren(...data.harnesses.map(p=>new Option(p.name,p.id)));
    if([...select.options].some(o=>o.value===preferred))select.value=preferred;
    const render=()=>{const plugin=data.harnesses.find(p=>p.id===select.value);field('manifestCaps').textContent=plugin?describe(plugin):''};
    select.onchange=render;render();
  }
  async function submit(fn){
    if(pending)return;
    pending=true;
    const buttons=[...dialog.querySelectorAll('button')];buttons.forEach(b=>b.disabled=true);
    try{await fn()}catch(err){field('harnessFeedback').textContent=err.message}
    finally{buttons.forEach(b=>b.disabled=false);pending=false}
  }
  field('installHarness').onclick=()=>submit(async()=>{
    const file=field('harnessPackage').files[0];
    if(!file||file.size>8*1024*1024)throw Error('请选择不超过 8 MiB 的 ZIP 文件');
    const installed=await request('/api/plugins/install',file,'application/zip');
    await loadPlugins(installed.id);field('harnessPackage').value='';
    field('harnessFeedback').textContent='已安装 '+installed.name+'，可以为它添加模型。';
    field('customModelId').focus();
  });
  field('addHarnessModel').onsubmit=e=>{
    e.preventDefault();submit(async()=>{
      const model=field('customModelId').value.trim();
      const result=await request('/api/studio',{op:'add_model',plugin:field('modelHarness').value,model});
      choice=result.id;
      field('harnessFeedback').textContent='模型已加入选择列表 · '+choice;
    });
  };
  field('closeHarness').onclick=()=>dialog.close();
  dialog.oncancel=e=>{if(pending)e.preventDefault()};
  dialog.onclose=()=>{if(callback)Promise.resolve(callback(choice)).catch(err=>console.error(err.message))};
  return {describe,open(onClose,preferred){
    callback=onClose;choice='';
    field('harnessPackage').value='';field('customModelId').value='';field('harnessFeedback').textContent='';
    dialog.showModal();submit(()=>loadPlugins(preferred));
  }};
})();
