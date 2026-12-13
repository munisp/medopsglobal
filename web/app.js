const $=id=>document.getElementById(id)
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]))
let state, selected, action, token='', busy=false
document.title=cfg.brand
for(const k of ['brand','label','sub','title'])$(k).textContent=cfg[k]
for(const k of ['accent','glow'])document.documentElement.style.setProperty('--'+k,cfg[k])
function buttons(keys){return keys.filter(k=>k!=='remit'||state?.demo!==false).map((k,i)=>'<button class="'+(i?'':'primary')+'" data-act="'+k+'">'+esc(cfg.forms[k][0])+'</button>').join('')}
$('top').innerHTML=buttons(cfg.top)
function download(name,data){
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([data],{type:'text/plain'}));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
async function sync(fields,background=false){
 if(fields&&!navigator.onLine)throw Error('Offline. Reconnect and review before saving.')
 let headers={'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()}
 if(token)headers.Authorization='Bearer '+token
 let res=await fetch('/api',{headers,method:fields?'POST':'GET',body:fields?JSON.stringify({rev:state.rev,action,fields}):undefined})
 if(res.status===401&&!fields){location.assign('/login');return}
 if(res.status===409)throw Error('The workspace changed. Refresh, review the latest data and try again.')
 if(res.status===402)throw Error('An active subscription is required. Open Billing.');if(!res.ok)throw Error((await res.json().catch(()=>({}))).error||'Request failed • '+res.status)
 const fresh=await res.json()
 if(background&&(busy||document.querySelector("dialog[open]")||fresh.rev<=state.rev||!experience.safe()))return
 state=fresh
 if(fields&&action==='rq_export'&&state.suite?.export){
   const result=state.suite.export
   download('MedOps-'+result.report.product+'-'+result.approval.digest.slice(0,12)+'.json',JSON.stringify(result,null,2))
   delete state.suite.export
 }
 window.dashboard?.update()
 if(window.productsView)window.productsView()
 $('mode').textContent=state.demo?'Sandbox':'Workspace';$('logout').hidden=state.demo
 if(state.demo===false)$('top').innerHTML=buttons(cfg.top)
 if(!window.dashboard)$('stats').innerHTML=state.metrics.map(([k,v])=>'<article>'+esc(k)+'<strong>'+esc(v)+'</strong></article>').join('')
 const before=$('filter').value
 $('filter').innerHTML=['All statuses',...new Set(state.rows.map(r=>r.status))].map(s=>'<option>'+esc(s)+'</option>').join('')
 if([...$('filter').options].some(o=>o.value===before))$('filter').value=before
 render()
}
function render(){
 let rows=state.rows.filter(r=>(!$('filter').selectedIndex||r.status===$('filter').value)&&[r.title,r.subtitle,r.meta,r.status].join(' ').toLowerCase().includes($('search').value.toLowerCase()))
 if(window.dashboard)rows=dashboard.refine(rows)
 let r=rows.find(x=>x.id===selected)||rows[0]
 selected=r?.id
 $('count').textContent=cfg.list+'  /  '+rows.length
 $('rows').innerHTML=rows.map(x=>'<button class="row '+(x.id===selected?'active':'')+'" aria-pressed="'+(x.id===selected)+'" data-id="'+esc(x.id)+'"><span>'+esc(x.title)+'<em>'+esc(x.subtitle)+'</em></span><mark class="'+(x.urgent?'hot':'')+'">'+esc(x.status)+'</mark><span>'+esc(x.value)+'<em>'+esc(x.meta)+'</em></span></button>').join('')||'<p class="empty">No matching claims. Clear the filters or add a claim.</p>'
 $('panel').innerHTML=r?'<label>'+esc(r.status)+'</label><h2>'+esc(r.title)+'</h2><pre>'+esc(r.detail)+'</pre><div class="actions">'+buttons(r.actions)+'</div><details open><summary>'+cfg.report+'</summary><pre>'+esc(r.report)+'</pre><button id="save">Download worksheet</button></details>':'Select or add a record.'
 if(state.remittance?.length)$('panel').innerHTML+='<details open><summary>Latest remittance review</summary><pre>'+esc(state.remittance.map(m=>m.claim+' • USD '+(m.paid_cents/100).toFixed(2)+' • '+m.review).join('\n'))+'</pre></details>'
 if(state.directory)$('panel').innerHTML+='<details><summary>Profile & library</summary><pre>'+esc(state.profile)+'\n'+esc(state.directory.map(x=>[x.name,x.skills,x.proof].join(' • ')).join('\n'))+'</pre></details>'
 if(r&&state.demo===false&&!state.portal)$('panel').insertAdjacentHTML('beforeend','<p>Assignment ID • '+esc(r.id)+'</p>')
 if(r)experience.claim(r)
 if(r)$('save').onclick=()=>download(r.id+'.txt',r.report)
}
const modal=document.querySelector('dialog'),form=document.querySelector('form')
function show(k){
 action=k;let [title,...fields]=cfg.forms[k];form.querySelector('h2').textContent=title
 $('inputs').innerHTML=fields.map(f=>{
 let [name,label,type='text']=f.split('|')
 let input=type==='long'?'<textarea required name="'+name+'"></textarea>':type.includes('/')?'<select required name="'+name+'"><option value="">Choose…</option>'+type.split('/').map(x=>'<option>'+esc(x)+'</option>').join('')+'</select>':'<input required name="'+name+'" type="'+type+'">'
 return '<label>'+esc(label)+input+'</label>'}).join('')
 form.querySelector('p').textContent='';modal.showModal()
}
form.onsubmit=async e=>{
 e.preventDefault();if(busy)return;busy=true;form.querySelector('.primary').disabled=true
 try{await sync({id:cfg.top.includes(action)&&action!=="connector"?"":selected,...Object.fromEntries(new FormData(form))});modal.close();window.dashboard?.notice('Changes saved')}catch(e){form.querySelector('p').textContent=e.message}finally{busy=false;form.querySelector('.primary').disabled=false}
}
$('cancel').onclick=()=>modal.close()
document.onclick=e=>{
 let b=e.target.closest('button');if(!b)return
 if(b.dataset.id){selected=b.dataset.id;render();$('panel').scrollIntoView({block:'nearest'})}
 if(b.dataset.act)show(b.dataset.act)
}
$('home').onclick=()=>location.reload()
$('events').onclick=()=>{$('panel').innerHTML='<h2>Activity</h2>'+state.history.map(e=>'<pre>'+esc([e.at,e.actor,e.action,e.ref].join(' • '))+'</pre>').join('');$('panel').scrollIntoView()}
$('export').onclick=()=>download(cfg.brand+'.json',JSON.stringify(state,null,2))
$('search').oninput=$('filter').onchange=render
window.addEventListener('DOMContentLoaded',()=>sync().catch(e=>{$('mode').textContent='Unavailable';window.dashboard?.notice(e.message)}))

async function call(path,data){
 const res=await fetch(path,{method:data?'POST':'GET',headers:{'Content-Type':'application/json'},body:data?JSON.stringify(data):undefined})
 if(res.status===401){location.assign('/login');throw Error('Sign in again')}
 if(!res.ok)throw Error(res.status===403?'This role lacks access.':res.status===409?'Check current membership, consent or billing status.':'Service unavailable. Check configuration.')
 return res.json()
}
function showPanel(html){
 $('panel').innerHTML=html
 $('panel').scrollIntoView({block:'nearest'})
}
async function inbox(data){
 try{
  const {jobs}=await call('/agents',data)
  showPanel('<h2>Agent queue</h2><p>Scheduled work runs in the background. Acknowledging a draft never sends it.</p>'+jobs.map(j=>'<section><label>'+esc(j.kind)+' • '+esc(j.status)+'</label><p>'+esc(state.rows.find(r=>r.id===j.subject)?.title||j.subject)+'</p><pre>'+esc(j.result||'Waiting for the next worker cycle')+'</pre>'+(['failed','review'].includes(j.status)?'<button data-job="'+j.id+'" data-retry="'+(j.status==='failed')+'">'+(j.status==='failed'?'Retry':'Acknowledge')+'</button>':'')+'</section>').join('')+(!jobs.length?'<p>No active tasks.</p>':''))
  document.querySelectorAll('[data-job]').forEach(b=>b.onclick=()=>inbox({id:b.dataset.job,retry:b.dataset.retry==='true'}))
 }catch(e){showPanel(esc(e.message))}
}
$('jobs').onclick=()=>inbox()
$('logout').onclick=async()=>{await fetch('/logout',{method:'POST'});location.replace('/login')}
$('plans').onclick=async()=>{
 try{
  const info=await call('/billing'),subject=info.care?selected:'org',contract=info.contracts.find(c=>c.subject===subject),r=state.rows.find(x=>x.id===selected)
  let html='<h2>Billing</h2><p>'+esc(info.care?r?.title||'Select a family':'Organization subscription')+'</p>'
  if(!info.enabled)html+='<pre>Preview only • payment processor disconnected</pre>'
  if(contract)html+='<p>'+esc(contract.plan)+' • '+esc(contract.status)+(contract.until?' • period ends '+esc(new Date(contract.until*1000).toISOString().slice(0,10)):'')+'</p>'
  for(const [plan,cost] of Object.entries(info.plans)){
   if(info.care&&r?.meta!==plan)continue
   html+='<pre>'+esc(plan)+' • USD '+cost/100+' per billing period · '+esc((info.products?.[plan]||[]).join(', '))+'</pre>'
   if(info.enabled&&info.products?.[plan]?.length&&(!contract||['pending','expired'].includes(contract.status)))html+='<button data-plan="'+esc(plan)+'">Open Stripe Checkout</button>'
  }
  if(contract?.portal)html+='<button data-plan="">Manage subscription</button>'
  if(!state.portal)html+='<p><button id="adjustments">Review refunds and disputes</button><button id="finance">Download receipt and exception report</button></p>'
  showPanel(html)
  if($('adjustments'))$('adjustments').onclick=reviewAdjustments
  if($('finance'))$('finance').onclick=async()=>{try{download('receipts.json',JSON.stringify(await call('/finance'),null,2))}catch(e){showPanel(esc(e.message))}}
  document.querySelectorAll('[data-plan]').forEach(b=>b.onclick=async()=>{
   try{b.disabled=true;const {url}=await call('/billing',{subject,plan:b.dataset.plan,portal:!b.dataset.plan});location.assign(url)}
   catch(e){showPanel(esc(e.message))}
  })
 }catch(e){showPanel(esc(e.message))}
}

$('servicesBtn').onclick=()=>{showPanel('<h2>Integration health</h2><div id="services"></div>');loadStatus()}
function node(tag,txt){const n=document.createElement(tag);n.textContent=txt??'';return n}
async function loadStatus(){
 const out=$("services")
 out.replaceChildren(node("p","Checking delivery status…"))
 try{
 const res=await fetch("/integration-status",{cache:"no-store"})
 if(!res.ok)throw Error()
 const data=await res.json()
 out.replaceChildren(node("p",data.enabled.length?"Enabled destinations • "+data.enabled.join(", "):"No outbound integration enabled."))
 if(data.enabled.includes("redis"))out.append(node("p","Redis latest revision · "+(data.cached??"No current entry")+" / workspace "+state.rev))
 for(const x of data.activity)out.append(node("p","Kafka · "+x.action+" · "+x.count+" observed · latest revision "+x.latest))
 for(const w of data.warnings)out.append(node("strong",w),node("br"))
 for(const [k,v] of Object.entries(data.heartbeats))out.append(node("p",k+" · last cycle "+new Date(v*1000).toLocaleString()))
 for(const row of data.delivery)out.append(node("p",row.destination+" · "+row.state+" · "+row.count+" · "+new Date(row.latest_update*1000).toLocaleString()))
 out.append(node("p","Journal entries without a TigerBeetle delivery record · "+data.untracked_journals))
 for(const row of data.exceptions){
  const wrapper=node("div")
  wrapper.append(node("p",row.destination+" · "+row.error+" · "+row.source))
  if(data.can_retry){
   const ticket=node("input"),b=node("button","Retry this delivery")
   ticket.placeholder="Incident ticket reference"
   ticket.setAttribute("aria-label","Incident ticket reference")
   b.onclick=async()=>{
    if(!ticket.value.trim()){ticket.focus();return}
    b.disabled=true
    try{
     const result=await fetch("/integration-retry",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({destination:row.destination,source:row.source,ticket:ticket.value})})
     if(!result.ok)throw Error()
     await loadStatus()
    }catch{wrapper.append(node("p","Retry not confirmed. Refresh before acting."))}
   }
   wrapper.append(ticket,b)
  }
  out.append(wrapper)
 }
 }catch{out.replaceChildren(node("p","Status unavailable. Check your access and service health."))}
}
async function reviewAdjustments(){
 try{
  const {adjustments}=await call('/finance')
  showPanel('<h2>Refunds and disputes</h2><p>Verify the Stripe transaction and principal against your settlement report. Approval records a journal entry only. A different administrator must approve.</p>')
  if(!adjustments.length)$('panel').append(node('p','No matched adjustments.'))
  for(const a of adjustments){
   const row=node('section')
   row.append(node('h3',a.kind+' · USD '+(a.cents/100).toFixed(2)),node('p',a.invoice+' · '+a.reference))
   if(a.ticket)row.append(node('p',a.ticket+' · proposed by '+a.proposer))
   if(a.reviewer)row.append(node('p','Posted by '+a.reviewer))
   else{
    const ticket=node('input'),button=node('button',a.proposer?'Approve journal':'Propose journal')
    if(!a.proposer){ticket.placeholder='Settlement review ticket';row.append(ticket)}
    button.onclick=async()=>{
     if(!a.proposer&&!ticket.value.trim()){ticket.focus();return}
     if(a.proposer&&!confirm('I independently verified this settlement and approve posting the principal.'))return
     button.disabled=true
     try{await call('/finance/adjustments',{id:a.id,op:a.proposer?'approve':'propose',ticket:ticket.value,confirmed:true});await reviewAdjustments()}
     catch{button.disabled=false;row.append(node('p','Check the invoice balance, your permissions and the independent reviewer requirement.'))}
    }
    row.append(button)
   }
   $('panel').append(row)
  }
 }catch(e){showPanel(esc(e.message))}
}
