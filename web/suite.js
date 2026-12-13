;(()=>{
let tab='Claims'
const proc=['payer|Payer or plan key','procedure|Procedure identifier'], units='units|Units|number', dates=['start|Effective from|date','end|Effective through|date'], checks=['eligibility|Eligibility|Verified/Inactive/Unknown','records|Documentation|Complete/Missing'], verify='check|Independent evidence review|Verified/'
const specialty='specialty|Specialty|Physical therapy/Rehabilitation/Sports medicine/Orthopedics'
for(const key of ['new','connector','fhir']) cfg.forms[key].push(specialty)
const review=['ticket|Review or correction reference',verify]
Object.assign(cfg.forms,{
 claim_review:['Record external specialty validation',specialty,...review],
 practice_setup:['Register practice','brand|Workspace brand','color|Accent hex color (e.g. #006961)','payer|Configured EDI payer ID','reference|Practice agreement reference'],
 practice_sign:['Verify onboarding evidence',...review],
 practice_cost:['Record monthly results','period|Month (YYYY-MM)','revenue|Recognized service revenue USD','minutes|Delivery minutes|number','hourly|Loaded hourly cost USD','direct|Other direct cost USD','reference|Finance record reference'],
 profile_add:['Import specialty rules','packet|Dated payer rules (JSON)|long'],
 profile_accept:['Approve specialty rules',...review],
 episode_add:['Register episode','packet|Benefit and certification details (JSON)|long'],
 visit_add:['Review encounter','packet|Complete day for one discipline (JSON)|long'],
 visit_return:['Return for correction',...review],
 visit_accept:['Verify and audit',...review],
 slo_import:['Refresh signed service measurements','packet|Signed monitoring envelope (JSON)|long'],
 mode_request:['Request next phase','mode|Requested phase|supervised/exception','ticket|Change reference'],
 mode_approve:['Approve next phase','mode|Reviewed phase|supervised/exception','ticket|Independent review reference'],
 mode_reject:['Reject phase request','ticket|Review reference'],
 mode_restrict:['Return to shadow','ticket|Incident or review reference'],
 status_once:['Request claim status once','reference|Authorized partner reference','check|Release this status inquiry|Authorized/'],
 dispatch_control:['Control outbound work','mode|New payer and X12 dispatches|Pause/Resume','ticket|Change ticket or incident reference'],
 peer_import:['Import approved benchmark','packet|Signed JSON envelope|long'],
 evidence_link:['Link FHIR evidence','document|Final DocumentReference ID from original EOB endpoint'],
 import_278:['Match 278 response','outbound|Outbound EDI file ID','inbound|Inbound EDI file ID'],
 policy_review:['Review incoming policy','result|Decision|Publish/Reject'],
 publish_rule:['Publish rate and policy',...proc,...dates,'rate|Allowed USD per unit','units|Unit threshold|number','auth|Prior authorization|Required/Optional','version|Unique version','source|Reviewed contract or policy reference'],
 contract_advanced:['Publish advanced contract',...proc,...dates,'method|Pricing method|Unit/Case/Percent','rate|Allowed USD per unit or case (0 for percent)','percent|Charge basis points (10000 if unused)','secondary|Secondary procedure basis points (10000 if unused)','units|Unit threshold|number','auth|Prior authorization|Required/Optional','version|Unique version','source|Contract evidence reference'],
 audit_batch:['Audit historical lines','batch|JSON array of historical service lines|long'],
 audit_refresh:['Reprice against current version'],
 auth_resolve:['Resolve authorization receipt','result|Confirmed receipt outcome|accepted/rejected/not_received','receipt|Confirmation ID','ticket|Independent evidence reference',verify],
 audit_open:['Open underpayment case','due|Verified filing deadline|date','owner|Analyst',verify],
 screen:['Screen a service','name|Service reference',...proc,specialty,'service|Service date|date',units,...checks],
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
 $('products').innerHTML=['Claims','Recover','Audit','Prevent','Specialties','Benchmarks','Connections','Fees','Practice','Reliability'].filter(n=>n!=='Practice'||state.suite.practice.steps).map(t=>'<button data-tab="'+t+'" class="'+(t===tab?'chosen':'')+'">'+t+'</button>').join('')
 $('worklist').hidden=tab!=='Claims';$('workspace').hidden=tab==='Claims'
 const s=state.suite
 const practice=s.practice
 if(practice.brand){
    $('brand').textContent=practice.brand
    document.documentElement.style.setProperty('--accent',practice.color)
 }
 let html=''
 function section(title,sub,tools=''){html+='<label>MEDOPS GLOBAL / '+esc(tab.toUpperCase())+'</label><h1>'+title+'</h1><p>'+sub+'</p><div class="actions">'+tools+'</div>'}
 if(tab==='Practice'&&practice.steps){
   cfg.forms.practice_evidence=['Attach evidence reference','step|Onboarding check|'+practice.steps.join('/'),'reference|Approved record reference','expires|Expiration|date']
   section('Practice onboarding','One isolated practice per deployment. Onboarding references help track work. Signed production acceptance remains mandatory.',practice.brand?btn('practice_evidence')+btn('practice_cost'):btn('practice_setup'))
   if(practice.brand){
     html+='<div class="summary">'+esc(practice.brand)+' · '+esc(practice.payer)+' · '+practice.missing.length+' outstanding checks</div>'
     html+=practice.steps.map(k=>{
       const x=practice.latest.find(x=>x.step===k)
       return row(k,x?x.ref+' · Expires '+x.expires:'Awaiting evidence',x&&!x.reviewer?btn('practice_sign',x.id):'',practice.missing.includes(k)?'Hold':'Verified')
     }).join('')
     html+='<h2>Delivery economics</h2><p>Reported service revenue and costs exclude patient collections.</p>'
     html+=practice.periods.map(x=>row(x.period+' · '+usd(x.profit)+' gross profit',usd(x.revenue)+' revenue · '+usd(x.cost)+' delivery cost · '+(x.revenue?(100*x.profit/x.revenue).toFixed(1)+'% margin':'No revenue'))).join('')||empty
   }
 }
 if(tab==='Specialties'){
   const z=s.specialty
   const detail=(title,data)=>'<details><summary>'+esc(title)+'</summary><pre>'+esc(JSON.stringify(data,null,2))+'</pre></details>'
   section('Specialty review','Use opaque references. Publish dated pricing in Audit, then approve the matching rules and register an episode. Review one complete service day per discipline. No claims are sent here.',btn('publish_rule')+btn('profile_add')+btn('episode_add'))
   if(state.demo)html+='<label>Practice data for form examples <select id="sampleDisc">'+['PT','OT','SLP','IRF','Sports','Ortho'].map(d=>'<option '+(d===sampleDisc?'selected':'')+'>'+d+'</option>').join('')+'</select></label><p>Use the buttons above in order. Review rules before entering the encounter. Synthetic data only.</p>'
   html+='<div class="summary">'+z.episodes.length+' episodes · '+z.visits.filter(x=>x.state==='Review').length+' pending · '+z.visits.filter(x=>x.state==='Reviewed').length+' audited</div>'
   html+='<h2>Encounter review</h2>'
   html+=[...z.visits].reverse().map(v=>{
    const ep=z.episodes.find(x=>x.id===v.episode)
    const cfg=z.profiles.find(x=>x.id===v.profile)
    const buttons=v.state==='Review'?btn('visit_return',v.id)+(v.flags.length?'':btn('visit_accept',v.id)):''
    return row(v.data.ref+' · '+v.state,ep.ref+' · '+v.data.discipline+' · '+v.data.service+' · '+v.units+' units · '+cfg.version+(v.ticket?' · '+v.ticket:''),buttons,v.flags.join(' • '))+detail('Review service lines and evidence',v.data)
   }).join('')||empty
   html+='<h2>Episode benefits</h2>'
   html+=[...z.episodes].reverse().map(x=>row(x.ref+' · '+x.specialty,x.payer+' · '+x.coverage+' · '+x.used_visits+' of '+x.visits+' visits · '+x.used_units+' of '+x.units+' units · Through '+x.end,btn('visit_add',x.id))+detail('Authorization and certification',x.disciplines)).join('')||empty
   html+='<h2>Specialty rules</h2>'
   html+=[...z.profiles].reverse().map(x=>row(x.specialty+' · '+x.payer,x.version+' · '+x.start+' – '+x.end+' · '+x.source,x.reviewer?'':btn('profile_accept',x.id),x.reviewer?'Reviewed · '+x.ticket:'Independent review required')+detail('Inspect rules and digest',x)).join('')||empty
 }
 if(tab==='Recover'){
   section('Recover','Build evidence-backed appeals and schedule follow-ups. Review the resulting packet in Claims and the specialist checklists in Agents.')
   html+=s.claims.filter(c=>c.status!=='Closed').sort((a,b)=>Number(b.alert)-Number(a.alert)||a.due.localeCompare(b.due)).map(c=>row(c.name+' · '+c.payer+' · '+usd(c.open),c.specialty+' · '+c.status+' · '+c.owner+' · Due '+c.due+(c.next?' · Follow-up '+c.next:''),(['Investigate','Review'].includes(c.status)?btn('team_appeal',c.id)+(c.ehr?btn('evidence_link',c.id):''):'')+(c.manual_review?btn('claim_review',c.id):'')+btn('follow_schedule',c.id)+(c.status==='Filed'&&!state.demo&&s.supervisor.effective!=='shadow'?btn('status_once',c.id):'')+btn('open',c.id,'View claim'),c.alert?'Follow-up due':'')).join('')||empty
 }
 if(tab==='Audit'){
   section('Audit','Compare historical remittances against dated fee schedules. Review patient responsibility and other offsets before opening a recovery case.',btn('publish_rule')+btn('contract_advanced')+btn('audit_batch')+btn('example','','Download input example'))
   html+='<div class="summary">'+s.audits.length+' lines · '+usd(s.audits.filter(x=>!x.stale&&!x.claim).reduce((n,x)=>n+x.gap,0))+' potential unassigned variance</div>'
   html+=s.audits.map(x=>row(x.name+' · '+x.payer+' · '+usd(x.gap)+' gap',(x.specialty||'Unclassified')+' · '+x.service+' · '+x.procedure+' × '+x.units+' · '+(x.method||'Unit')+' '+(x.factor??10000)/100+'% · Allowed '+usd(x.expected)+' · Paid '+usd(x.paid)+' · '+x.source,x.claim?btn('open',x.claim,'View claim'):x.stale?btn('audit_refresh',x.id):x.gap?btn('audit_open',x.id):'',x.stale?'Policy changed. Review contract.':x.balance===0?'Zero balance':'')).join('')
   if(s.proposals.length)html+='<h2>Incoming policy updates</h2>'+s.proposals.map(x=>row(x.payer+' · '+x.procedure+' · '+x.version,x.source+' · '+x.start+' – '+x.end+' · '+usd(x.rate)+' per unit · Limit '+x.limit+' · Authorization '+x.auth,btn('policy_review',x.id))).join('')
   html+='<h2>Contract and policy history</h2>'+([...s.rules].reverse().map(x=>row(x.payer+' · '+x.procedure+' · '+x.version,x.start+' – '+x.end+' · '+(x.method==='Percent'?x.percent/100+'% of charges':usd(x.rate)+' / '+(x.method||'unit'))+' · Limit '+x.limit+' · Authorization '+x.auth+' · '+x.source)).join('')||empty)
 }
 if(tab==='Prevent'){
   section('Prevent','Review service exceptions before billing. Scores are experimental and cannot determine coverage. A request receipt is not a payer approval.',btn('screen')+btn('publish_rule'))
   html+=s.screens.map(x=>{
    let tools=''
    if(!x.outcome){
     if(x.pending)tools=x.request==='review'?btn('auth_retry',x.id)+btn('auth_resolve',x.id):x.request==='queued'?btn('auth_cancel',x.id):''
     else tools=btn('rescreen',x.id)+(x.proposed?btn('auth_review',x.id):btn('auth_record',x.id))+(!state.demo?btn('auth_send',x.id)+btn('import_278',x.id):'')+btn('outcome',x.id)
    }
    const risk=x.risk?'Experimental risk score '+x.risk.score+'/100 on '+x.risk.samples+' cases · '+x.risk.drivers.join(', '):'Insufficient adjudicated history'
    return row(x.name+' · '+x.payer+' · '+x.service,x.specialty+' · '+x.procedure+' × '+x.units+' · '+(x.source||'Policy pending')+' · '+risk+' · Authorization '+x.decision+(x.request?' · Request '+x.request+' '+(x.receipt||''):'')+(x.proposed?' · '+x.proposed.decision+' '+x.proposed.reference+' '+x.proposed.valid_from+' – '+x.proposed.valid_until+' × '+x.proposed.approved_units:'')+(x.outcome?' · '+x.outcome:''),tools,x.flags.join(' • '))
   }).join('')||empty
 }
 if(tab==='Benchmarks'){
   section('Recovery benchmarks','Local claims and separately approved peer summaries. Collections divided by disputed dollars, net of recorded reversals. These figures do not establish incremental impact.',btn('metrics','','Export cohorts'))
   html+=btn('peer_import')
   html+=s.assurance.peer.map(x=>row(x.specialty+' · '+x.rate_bps/100+'% net recovery at 90 days',x.organizations+' practices · '+x.cases+' cases · Period ended '+x.end)).join('')
   html+='<h2>Practice cohorts</h2>'
   html+=s.benchmarks.map(b=>row(b.specialty+' · '+b.payer+' · '+b.reason+' · '+(100*b.recovered/b.disputed).toFixed(1)+'% recovered',b.cases+' cases · '+b.closed+' closed · '+usd(b.recovered)+' collected of '+usd(b.disputed))).join('')||empty
 }
 if(tab==='Connections'){
   section('EHR connections','Named FHIR endpoint profiles for active ExplanationOfBenefit reads. Administrators provision each connection. Validate vendor access and scopes before use.')
   html+=['Default','Epic','Oracle','athenahealth','WebPT','Medplum','Other'].map(n=>row(n,s.integrations.includes(n)?'Configured · verify with an authorized read':'Requires configured FHIR endpoint and token',s.integrations.includes(n)?btn('connector',n,'Fetch EOB'):'')).join('')
 }
 if(tab==='Reliability'){
   const m=s.assurance,percent=n=>n==null?'Insufficient data':(100*n).toFixed(1)+'%'
   section('Automation reliability','Pause stops new payer and X12 dispatches. Already-started work and inbound reconciliation can continue.',btn('dispatch_control'))
   const a=s.supervisor
   html+='<div class="summary">'+(m.paused?'Dispatch paused':'Dispatch permitted only within the effective mode')+' · '+esc(a.effective.toUpperCase())+'</div>'
   const tools=(state.demo?'':btn('slo_import')+(a.pending?btn('mode_approve')+btn('mode_reject'):a.mode==='exception'?'':btn('mode_request')))+(a.mode!=='shadow'?btn('mode_restrict'):'')
   html+=row('Configured mode · '+a.mode+(a.pending?' · Pending '+a.pending:''),a.end?'Last signed window ended '+new Date(a.end*1000).toISOString()+' · '+a.phase:'No current signed measurement window',tools,a.issues.join(' • ')||(a.incident||''))
   html+='<h2>Production targets · rolling 30 days</h2><div class="targets">'+a.checks.map(x=>row(x.label+' · '+x.target,x.observed,'',x.status==='Pass'?'':x.status)).join('')+'</div>'
   html+='<h2>Operating responsibilities</h2><p>Automated steps and required reviews. Counts show outstanding detected items.</p>'
   html+='<div class="targets">'+a.workers.map(([name,work,review])=>row(name,work+' · '+review,'',a.counts[name]?a.counts[name]+' open':'')).join('')+'</div>'
   html+='<h2>Partner request states</h2>'+row('Current snapshot',Object.entries(m.partner).map(([key,n])=>key+' '+n).join(' · ')||'No partner requests')
   html+='<h2>Denial prediction at the first eligible screen</h2>'
   html+=row(m.cases+' later outcomes · '+m.denied+' denials',m.unscored+' without a prospective score · Precision '+percent(m.precision)+' · Recall '+percent(m.recall),'',m.false_negatives+' missed denials · '+m.false_positives+' false alerts')
   html+=row('Brier score · lower is better','Original '+(m.brier.raw??'—')+' · Shadow calibration '+(m.brier.adjusted??'—')+' · Change in denial rate over prior period '+percent(m.drift))
   html+=m.bands.map(x=>row('Risk band '+x.band+' · '+x.n+' outcomes','Predicted '+percent(x.predicted)+' · Observed '+percent(x.actual))).join('')
   html+='<p>Only adjudications recorded after the forecast day count. Scores are experimental. A small sample or missing outcomes can distort results.</p>'
 }
 if(tab==='Fees'){
   section('Outcome billing','Only reviewed 835 allocations above the agreed baseline count. Credits follow reversals. Records are for finance review and never automatically charge a customer.',btn('fees','','Export fee register'))
   html+='<p>'+Object.entries(s.plans).map(([k,v])=>k+' '+(v[1]?v[1]/100+'%':'5–7%')).join(' · ')+'</p>'
   html+=s.claims.map(c=>row(c.name+' · '+(c.plan||'No agreement'),'Earned '+usd(c.fee)+' · Recorded '+usd(c.billed)+' · Difference '+usd(c.fee-c.billed),c.plan?(c.fee!==c.billed?btn('fee_issue',c.id,c.fee>c.billed?'Review fee':'Review credit'):''):c.status!=='Closed'?btn('fee_terms',c.id):'')).join('')||empty
 }
 $('workspace').innerHTML=html
}
$('products').onclick=e=>{if(e.target.dataset.tab){tab=e.target.dataset.tab;view()}}
let sampleDisc='PT'
$('workspace').addEventListener('change',e=>{if(e.target.id==='sampleDisc')sampleDisc=e.target.value})
$('workspace').onclick=async e=>{
 const {op,key}=e.target.dataset
 if(!op)return
 if(op==='open'){tab='Claims';selected=key;$('filter').selectedIndex=0;$('search').value='';render();view();return}
 if(['example','metrics','fees'].includes(op)){
 const data=op==='example'?[{name:'LINE-001',specialty:'Physical therapy',payer:'Sample Plan',procedure:'TEST1',service:'2026-01-01',units:'2',paid:'110',responsibility:'20',other:'0',balance:'0'}]:op==='metrics'?state.suite.benchmarks:state.suite.claims.flatMap(c=>c.entries.map(x=>({...x,claim:c.name})))
 download('MedOps-'+op+'.json',JSON.stringify(data,null,2));return
 }
 let sample=null
 if(tab==='Specialties' && state.demo && ['publish_rule','profile_add','episode_add','visit_add'].includes(op)){
    const data=await fetch('/specialty-examples.json').then(r=>r.json())
    sample=data[sampleDisc][op]
 }
 show(op)
 if(sample){
    if(op==='publish_rule'){
      for(const [k,v] of Object.entries(sample)){if(form.elements.namedItem(k))form.elements.namedItem(k).value=v;else{const field=document.createElement('input');field.type='hidden';field.name=k;field.value=v;$('inputs').append(field)}}
    }else form.elements.packet.value=JSON.stringify(sample,null,2)
 }
 if(op==='contract_advanced')action='publish_rule'
 const input=document.createElement('input');input.type='hidden';input.name=op==='connector'?'connection':'id';input.value=key;$('inputs').append(input)
 if(['profile_add','episode_add','visit_add','audit_batch','slo_import'].includes(op)){
  const file=document.createElement('input');file.type='file';file.accept='.json'
  file.onchange=async()=>{if(file.files.length)form.elements[op==='audit_batch'?'batch':'packet'].value=await file.files[0].text()}
  $('inputs').prepend(file)
 }
}
document.querySelector('nav').addEventListener('click',()=>{tab='Claims';view()},true)
view()
})()
