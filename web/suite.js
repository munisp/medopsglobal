;(()=>{
let tab='Claims'
const proc=['payer|Payer or plan key','procedure|Procedure identifier'], units='units|Units|number', dates=['start|Effective from|date','end|Effective through|date'], checks=['eligibility|Eligibility|Verified/Inactive/Unknown','records|Documentation|Complete/Missing'], verify='check|Independent evidence review|Verified/'
Object.assign(cfg.forms,{
 policy_review:['Review incoming policy','result|Decision|Publish/Reject'],
 publish_rule:['Publish rate and policy',...proc,...dates,'rate|Allowed USD per unit','units|Unit threshold|number','auth|Prior authorization|Required/Optional','version|Unique version','source|Reviewed contract or policy reference'],
 audit_batch:['Audit historical lines','batch|JSON array of historical service lines|long'],
 audit_refresh:['Reprice against current version'],
 auth_resolve:['Resolve authorization receipt','result|Confirmed receipt outcome|accepted/rejected/not_received','receipt|Confirmation ID','ticket|Independent evidence reference',verify],
 audit_open:['Open underpayment case','due|Verified filing deadline|date','owner|Analyst',verify],
 screen:['Screen a service','name|Service reference',...proc,'specialty|Specialty','service|Service date|date',units,...checks],
 rescreen:['Refresh service checks',...checks],
 auth_send:['Request authorization','reference|Approved partner record reference','check|Send to configured partner|Authorized/'],
 auth_retry:['Resume status check'],auth_cancel:['Cancel unsent request'],
 auth_record:['Record payer decision','decision|Payer decision|Approved/Denied','reference|Payer evidence reference',...dates,units],
 auth_review:['Review decision',verify],
 outcome:['Record adjudication','outcome|Final disposition|Paid/Denied','eob|EOB reference'],
 follow_schedule:['Schedule follow-up','days|Interval in days (1–30)|number','mode|Follow-up method|Reminder/Automatic','reference|Partner reference or task key','check|Authorize selected method|Authorized/'],
 team_appeal:['Build appeal packet','coding|Coding findings and evidence references|long','records|Documentation findings and references|long','policy|Payer policy and applicable version|long','correction|Specific correction requested|long'],
 fee_terms:['Record outcome agreement','plan|Agreement|Starter/Professional/Growth/Enterprise/Strategic','bps|Strategic rate in basis points (500–700). Enter 0 for preset plans','baseline|Excluded baseline USD','contract|Signed agreement reference'],
 fee_issue:['Record reviewed fee or credit',verify]
})
const usd=n=>(n/100).toLocaleString('en-US',{style:'currency',currency:'USD'})
const btn=(op,id='',label=cfg.forms[op][0])=>'<button data-op="'+op+'" data-key="'+esc(id)+'">'+esc(label)+'</button>'
const row=(title,detail,tools='',flag='')=>'<div class="suiteRow"><div><strong>'+esc(title)+'</strong><p>'+esc(detail)+'</p><span class="warn">'+esc(flag)+'</span></div><div class="actions">'+tools+'</div></div>'
const empty='<p class="empty">No records in this view yet.</p>'
const view=window.productsView=()=>{
 if(!state?.suite)return
 $('products').innerHTML=['Claims','Recover','Audit','Prevent','Benchmarks','Connections','Fees'].map(t=>'<button data-tab="'+t+'" class="'+(t===tab?'chosen':'')+'">'+t+'</button>').join('')
 $('worklist').hidden=tab!=='Claims';$('workspace').hidden=tab==='Claims'
 const s=state.suite
 let html=''
 function section(title,sub,tools=''){html+='<label>MEDOPS GLOBAL / '+esc(tab.toUpperCase())+'</label><h1>'+title+'</h1><p>'+sub+'</p><div class="actions">'+tools+'</div>'}
 if(tab==='Recover'){
   section('Recover','Build evidence-backed appeals and schedule follow-ups. Review the resulting packet in Claims and the specialist checklists in Agents.')
   html+=s.claims.filter(c=>c.status!=='Closed').sort((a,b)=>Number(b.alert)-Number(a.alert)||a.due.localeCompare(b.due)).map(c=>row(c.name+' · '+c.payer+' · '+usd(c.open),c.status+' · '+c.owner+' · Due '+c.due+(c.next?' · Follow-up '+c.next:''),(['Investigate','Review'].includes(c.status)?btn('team_appeal',c.id):'')+btn('follow_schedule',c.id)+btn('open',c.id,'View claim'),c.alert?'Follow-up due':'')).join('')||empty
 }
 if(tab==='Audit'){
   section('Audit','Compare historical remittances against dated fee schedules. Review patient responsibility and other offsets before opening a recovery case.',btn('publish_rule')+btn('audit_batch')+btn('example','','Download input example'))
   html+='<div class="summary">'+s.audits.length+' lines · '+usd(s.audits.filter(x=>!x.stale&&!x.claim).reduce((n,x)=>n+x.gap,0))+' potential unassigned variance</div>'
   html+=s.audits.map(x=>row(x.name+' · '+x.payer+' · '+usd(x.gap)+' gap',x.service+' · '+x.procedure+' × '+x.units+' · Allowed '+usd(x.expected)+' · Paid '+usd(x.paid)+' · '+x.source,x.claim?btn('open',x.claim,'View claim'):x.stale?btn('audit_refresh',x.id):x.gap?btn('audit_open',x.id):'',x.stale?'Policy changed. Review contract.':x.balance===0?'Zero balance':'')).join('')
   if(s.proposals.length)html+='<h2>Incoming policy updates</h2>'+s.proposals.map(x=>row(x.payer+' · '+x.procedure+' · '+x.version,x.source+' · '+x.start+' – '+x.end+' · '+usd(x.rate)+' per unit · Limit '+x.limit+' · Authorization '+x.auth,btn('policy_review',x.id))).join('')
   html+='<h2>Contract and policy history</h2>'+([...s.rules].reverse().map(x=>row(x.payer+' · '+x.procedure+' · '+x.version,x.start+' – '+x.end+' · '+usd(x.rate)+'/unit · Limit '+x.limit+' · Authorization '+x.auth+' · '+x.source)).join('')||empty)
 }
 if(tab==='Prevent'){
   section('Prevent','Review service exceptions before billing. Scores are experimental and cannot determine coverage. A request receipt is not a payer approval.',btn('screen')+btn('publish_rule'))
   html+=s.screens.map(x=>{
    let tools=''
    if(!x.outcome){
     if(x.pending)tools=x.request==='review'?btn('auth_retry',x.id)+btn('auth_resolve',x.id):x.request==='queued'?btn('auth_cancel',x.id):''
     else tools=btn('rescreen',x.id)+(x.proposed?btn('auth_review',x.id):btn('auth_record',x.id))+(!state.demo?btn('auth_send',x.id):'')+btn('outcome',x.id)
    }
    const risk=x.risk?'Experimental risk score '+x.risk.score+'/100 on '+x.risk.samples+' cases · '+x.risk.drivers.join(', '):'Insufficient adjudicated history'
    return row(x.name+' · '+x.payer+' · '+x.service,x.procedure+' × '+x.units+' · '+(x.source||'Policy pending')+' · '+risk+' · Authorization '+x.decision+(x.request?' · Request '+x.request+' '+(x.receipt||''):'')+(x.proposed?' · '+x.proposed.decision+' '+x.proposed.reference+' '+x.proposed.valid_from+' – '+x.proposed.valid_until+' × '+x.proposed.approved_units:'')+(x.outcome?' · '+x.outcome:''),tools,x.flags.join(' • '))
   }).join('')||empty
 }
 if(tab==='Benchmarks'){
   section('Recovery benchmarks','Within this practice only. Collections divided by disputed dollars, net of recorded reversals. These figures do not establish incremental impact.',btn('metrics','','Export cohorts'))
   html+=s.benchmarks.map(b=>row(b.payer+' · '+b.reason+' · '+(100*b.recovered/b.disputed).toFixed(1)+'% recovered',b.cases+' cases · '+b.closed+' closed · '+usd(b.recovered)+' collected of '+usd(b.disputed))).join('')||empty
 }
 if(tab==='Connections'){
   section('EHR connections','Named FHIR endpoint profiles for active ExplanationOfBenefit reads. Administrators provision each connection. Validate vendor access and scopes before use.')
   html+=['Default','Epic','Oracle','athenahealth','WebPT','Medplum','Other'].map(n=>row(n,s.integrations.includes(n)?'Configured · verify with an authorized read':'Requires configured FHIR endpoint and token',s.integrations.includes(n)?btn('connector',n,'Fetch EOB'):'')).join('')
 }
 if(tab==='Fees'){
   section('Outcome billing','Only reviewed 835 allocations above the agreed baseline count. Credits follow reversals. Records are for finance review and never automatically charge a customer.',btn('fees','','Export fee register'))
   html+='<p>'+Object.entries(s.plans).map(([k,v])=>k+' '+(v[1]?v[1]/100+'%':'5–7%')).join(' · ')+'</p>'
   html+=s.claims.map(c=>row(c.name+' · '+(c.plan||'No agreement'),'Earned '+usd(c.fee)+' · Recorded '+usd(c.billed)+' · Difference '+usd(c.fee-c.billed),c.plan?(c.fee!==c.billed?btn('fee_issue',c.id,c.fee>c.billed?'Review fee':'Review credit'):''):c.status!=='Closed'?btn('fee_terms',c.id):'')).join('')||empty
 }
 $('workspace').innerHTML=html
}
$('products').onclick=e=>{if(e.target.dataset.tab){tab=e.target.dataset.tab;view()}}
$('workspace').onclick=e=>{
 const {op,key}=e.target.dataset
 if(!op)return
 if(op==='open'){tab='Claims';selected=key;$('filter').selectedIndex=0;$('search').value='';render();view();return}
 if(['example','metrics','fees'].includes(op)){
 const data=op==='example'?[{name:'LINE-001',payer:'Sample Plan',procedure:'TEST1',service:'2026-01-01',units:'2',paid:'110',responsibility:'20',other:'0',balance:'0'}]:op==='metrics'?state.suite.benchmarks:state.suite.claims.flatMap(c=>c.entries.map(x=>({...x,claim:c.name})))
 download('MedOps-'+op+'.json',JSON.stringify(data,null,2));return
 }
 show(op)
 const input=document.createElement('input');input.type='hidden';input.name=op==='connector'?'connection':'id';input.value=key;$('inputs').append(input)
 if(op==='audit_batch'){
  const file=document.createElement('input');file.type='file';file.accept='.json'
  file.onchange=async()=>{if(file.files.length)form.elements.batch.value=await file.files[0].text()}
  $('inputs').prepend(file)
 }
}
document.querySelector('nav').addEventListener('click',()=>{tab='Claims';view()},true)
view()
})()
