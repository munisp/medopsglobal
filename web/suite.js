;(()=>{
let tab='Overview',rqFilter='All'
const proc=['payer|Payer or plan key','procedure|Procedure identifier'], units='units|Units|number', dates=['start|Effective from|date','end|Effective through|date'], checks=['eligibility|Eligibility|Verified/Inactive/Unknown','records|Documentation|Complete/Missing'], verify='check|Independent evidence review|Verified/'
const specialty='specialty|Specialty|Physical therapy/Rehabilitation/Sports medicine/Orthopedics'
for(const key of ['new','connector','fhir']) cfg.forms[key].push(specialty)
const review=['ticket|Review or correction reference',verify]
Object.assign(cfg.forms,{
 review_run:['Assess review packet','packet|Approved pseudonymous JSON or sample|long'],
 review_probe:['Check FHIR capabilities','reference|Authorization reference'],
 review_verify:['Record independent review','ticket|Evidence reference'],
 review_revoke:['Withdraw result','ticket|Withdrawal reference'],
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
const chartBase=['mode|Review type|Prospective/Retrospective/Verification','service|Encounter date|date','check|Confirm patient and service match|Matched/']
const packet='packet|JSON data or upload|long'
const tracks=['Practice','Billing partner','Health plan','Advisor']
const stages=['Research','Contacted','Discovery','Scoped','Agreement','Pilot','Evaluation','Renewed','Closed','Do not contact']
let model='V28'
Object.assign(cfg.forms,{
 cert_refresh:['Check signed release and payer enrollment'],
 iq_library:['Import coding library',packet],
 iq_publish:['Approve coding library',...review],
 iq_chart:['Extract chart evidence',...chartBase,packet],
 iq_fhir:['Retrieve linked FHIR chart',...chartBase,'document|Final DocumentReference ID'],
 iq_code:['Review spans','disposition|Finding|No change/Review addition/Review removal/Query','ticket|Coding record reference','packet|JSON decisions in span order|long'],
 iq_validate:['Verify coding','result|Action|Verify/Return','ticket|Evidence reference'],
 iq_sample:['Create audit sample','mode|Audit type|Mock RADV/HHS RADV/Contract RADV/National RADV','count|Charts|number','ticket|Audit reference'],
 iq_audit:['Record audit','result|Finding|Supported/Discrepancy','ticket|Evidence reference'],
 iq_link:['Link chart evidence','member|Member key','product|Review area|Risk/Quality','target|Review category or measure key','chart|Chart ID','span|Supported span number (starts at 1)|number','ticket|Crosswalk and evidence reference','check|Confirm identity, service year and authorization|Matched/'],
 iq_decide:['Decide evidence','decision|Decision|Accept evidence/Return','ticket|Independent evidence reference'],
 iq_scores:['Compare CMS scores','ticket|Scoring run reference',packet],
 iq_reconcile:['Review comparison','decision|Decision|Reconciled/Return','check|SHA-256 of canonical scoring packet','ticket|Validation reference'],
 iq_model:['Load shadow model','ticket|Validation record',packet],
 iq_reference:['Load peer rates','ticket|Benchmark approval',packet],
 iq_release:['Check product evidence','packet|Signed deployment evidence (JSON)|long'],
 reg_stage:['Stage signed filing','ticket|Filing review reference',packet],
 reg_approve:['Approve filing','ticket|Independent approval reference'],
 reg_cancel:['Cancel filing','ticket|Reason reference'],
 reg_publish:['Release to pickup','check|Confirm the exact payload SHA-256','ticket|Release authorization'],
 reg_response:['Record signed response','ticket|Reconciliation reference',packet],
 pi_demo:['Load synthetic analysis','ticket|Exercise reference'],
 pi_import:['Import population analysis','ticket|Approval reference',packet],
 pi_simulate:['Simulate RAF','blend|V28 weight 0–100|number','stress|Sensitivity −20 to 20 percent|number','ticket|Scenario reference'],
 pi_refer:['Request clinical review','check|Authorized internal referral|Authorized/','ticket|Clinical authorization reference'],
 pi_close:['Close referral','decision|Outcome|Reviewed/Declined/Cancelled','ticket|Clinical review reference'],
 rq_import:['Import events and scores','ticket|Input reference',packet],
 rq_assign:['Assign review','owner|Assigned user ID or @me','due|Due date|date','ticket|Work reference'],
 rq_propose:['Submit findings','result|Finding|No change/Unable to verify/Evidence confirmed/Variance explained/New observation','reference|Accepted link ID, observation JSON or review reference','ticket|Source record reference'],
 rq_review:['Review findings','decision|Decision|Accept/Return','ticket|Review reference'],
 rq_sign:['Approve report','ticket|Approval reference'],
 rq_export:['Download report','ticket|Authorized use reference'],
 rq_receipt:['Record receipt','check|Report SHA-256','ticket|External receipt reference'],
 rq_reopen:['Reopen report','ticket|Reason reference'],
 plan_load:['Import plan cohort',packet],
 plan_review:['Approve plan inputs',...review],
 plan_follow:['Record follow-up','member|Member key','result|Status|Assigned/Retrieved/Unable/Reviewed/Do not contact','ticket|Record reference'],
 lead_import:['Import organizations','owner|Account owner','packet|Approved organization list (JSON)|long'],
 lead_deal:['Price opportunity','monthly|Proposed monthly USD|number','close|Expected close|date','ticket|Proposal reference'],
 lead_check:['Add onboarding evidence','step|Check|Contract/Privacy/Identity/Integration/Recovery/Acceptance','ticket|Evidence reference','expires|Valid until|date'],
 lead_verify:['Verify onboarding evidence','step|Check|Contract/Privacy/Identity/Integration/Recovery/Acceptance','ticket|Matching evidence reference'],
 lead_demo:['Generate synthetic demo'],
 lead_add:['Add target account','company|Organization','track|Audience|'+tracks.join('/'),'owner|Account owner'],
 lead_step:['Update pipeline','stage|Stage|'+stages.join('/'),'due|Next review date (ignored on close)|date','ticket|Activity reference']
})
const more=(title,obj)=>'<details><summary>'+esc(title)+'</summary><pre>'+esc(typeof obj==='string'?obj:JSON.stringify(obj,null,2))+'</pre></details>'
const metrics=obj=>'<div class="iqMetrics">'+Object.entries(obj).map(([k,v])=>'<div>'+esc(k)+'<strong>'+esc(v)+'</strong></div>').join('')+'</div>'

const usd=n=>(n/100).toLocaleString('en-US',{style:'currency',currency:'USD'})
const btn=(op,id='',label=cfg.forms[op][0])=>'<button data-op="'+op+'" data-key="'+esc(id)+'">'+esc(label)+'</button>'
const row=(title,detail,tools='',flag='')=>'<div class="suiteRow"><div><strong>'+esc(title)+'</strong><p>'+esc(detail)+'</p><span class="warn">'+esc(flag)+'</span></div><div class="actions">'+tools+'</div></div>'
const empty='<p class="empty">No records in this view yet.</p>'
const view=window.productsView=()=>{
 if(!state?.suite)return
 dashboard.layout(tab,['Insights','Advisor',...(state.experience.admin?["Command","Lab","RevenueOps"]:[]),'Alerts',...(state.experience.admin?['Sharing']:[]),...(state.suite.pathways?['Map']:[]),...(state.suite.review_runs?['Reviews']:[]),...(state.suite.executive?['Executive']:[]),'Claims','Recover','Audit','Prevent','Specialties','Benchmarks','Connections','Fees','Practice','IQ','Charts','Population','Risk','Quality','Outreach','Reliability'] .filter(n=>n==='Outreach'?!!state.suite.outreach:n==='Charts'?!!state.suite.intelligence:['Risk','Quality','Population'].includes(n)?!!state.suite.populations:!['Practice','IQ','Charts','Population','Outreach'].includes(n)||state.suite.practice.steps))
 const s=state.suite
 const practice=s.practice
 if(!practice.brand){$('brand').textContent=cfg.brand;document.documentElement.style.setProperty('--accent',cfg.accent)}
 if(practice.brand){
    $('brand').textContent=practice.brand
    document.documentElement.style.setProperty('--accent',practice.color)
 }
 let html=''
 function section(title,sub,tools=''){html+='<label>MEDOPS GLOBAL / '+esc(tab.toUpperCase())+'</label><h1>'+title+'</h1><p>'+sub+'</p><div class="actions">'+tools+'</div>'}
 if(tab==='IQ'&&s.iq){
   section('MedOps IQ','Start with Revenue and Integrity. Check the supporting evidence for each deployment before launch.',btn('iq_release'))
   const routes={Revenue:['Claims','Recover','Fees','Connections'],Integrity:['Charts','Audit','Prevent'],Risk:['Risk','Population','Charts','Benchmarks'],Quality:['Quality','Population','Specialties','Practice']}
   const all=s.iq.links
   html+=metrics({'Claims':s.claims.length,'Charts':s.intelligence?.charts.length??'Unavailable','Pending links':all.filter(x=>x.state==='Pending').length,'Held links':all.filter(x=>x.state==='Held').length})
   for(const c of s.iq.cards){
     html+=row('MedOps '+c.name,c.scope?c.scope+' · Expires '+c.expires:'Awaiting independent evidence',c.included?routes[c.name].map(t=>btn('navigate',t,t)).join(''):'',!c.included?'Outside subscription':c.blocked.length?'Missing checks · '+c.blocked.join(', ').replaceAll('_',' '):'Evidence current')
   }
   html+='<h2>Evidence review</h2><p>Link an approved plan in Population. Review the original document and authorized identity crosswalk before acceptance. Source measures and claims stay unchanged.</p>'
   html+=[...all].reverse().map(x=>row(x.label+' · '+x.member+' · '+x.target,x.product+' · '+x.claim+' · Span '+x.span,!x.decision?btn('iq_decide',x.id):'',x.state+(x.state==='Accept evidence'?' · '+x.outcome+' '+(x.observed_period||''):''))+more('Inspect review trail',x)).join('')||empty
 }
 if(tab==='Charts'&&s.intelligence){
   const x=s.intelligence
   section('Chart evidence','Review evidence against the original document. These findings never add or remove codes automatically.',btn('iq_library')+btn('iq_sample')+btn('iq_model'))
   html+=row('Clinical model · '+x.monitor.state,'Scores are hidden from coders. Metrics reflect verified candidate decisions only.')+more('Performance by model',x.monitor)
   html+=metrics({'Charts':x.charts.length,'Awaiting coding':x.charts.filter(c=>c.state==='Coding').length,'Verified':x.charts.filter(c=>c.state==='Verified').length,'Corrections':x.charts.filter(c=>c.state==='Correction').length})
   html+='<h2>Coding queue</h2>'
   html+=[...x.charts].reverse().map(c=>{
     const a=c.audit
     const tools=c.state==='Verification'?btn('iq_validate',c.id):c.state!=='Verified'?btn('iq_code',c.id):a&&!a.result?btn('iq_audit',c.id):''
     return row(c.claim+' · '+c.state,c.mode+' · '+c.service+' · '+c.source+' · '+c.spans.length+' spans · '+c.version+' · Review priority '+c.uncertainty,tools,a?a.mode+' · '+(a.result||'Pending'):'')+more('Inspect spans, decisions and provenance',c)
   }).join('')||empty
   html+='<h2>Review libraries</h2>'
   html+=[...x.libraries].reverse().map(l=>row(l.version,l.source,l.reviewer?'':btn('iq_publish',l.id),l.reviewer?'Approved':'Awaiting review')+more('Inspect mappings',l.terms)).join('')||empty
   html+='<h2>Eligible claims</h2>'
   html+=s.claims.filter(c=>['Investigate','Review'].includes(c.status)).map(c=>row(c.name,c.specialty+' · '+c.payer,btn('iq_chart',c.id)+(c.ehr&&!state.demo?btn('iq_fhir',c.id):''))).join('')||empty
   html+=more('Reviewed annotation counts',x.feedback)
 }
 if(['Risk','Quality'].includes(tab)&&s.pathways){
   const risk=tab==='Risk'
   const plans=s.pathways.filter(d=>d.product===tab).reverse()
   section('MedOps '+tab,risk?'Review historical categories and score differences. A variance is a reason to investigate, never a diagnosis.':'Trace measure gaps to coded events and review new observations. Results remain internal until independently validated.',btn('navigate','Population','Manage inputs')+btn('rq_import')+(risk&&state.demo&&!plans.some(p=>p.name==='SIM-Plan')?btn('pi_demo'):''))
   const work=plans.flatMap(d=>d.tasks)
   html+=metrics({'Plans':plans.length,'Open items':work.filter(x=>x.state!=='Reviewed').length,'Overdue':work.filter(x=>x.overdue).length,'Reviewed':work.filter(x=>x.state==='Reviewed').length})
   html+='<label>Show <select id="rqFilter">'+['All','Outstanding','Assigned','Submitted','Overdue','Held','Reviewed',...(risk?['Discovery','Integrity','No historical match']:[])].map(v=>'<option '+(v===rqFilter?'selected':'')+'>'+v+'</option>').join('')+'</select></label>'
   if(!plans.length)html+='<p>Import a package, then approve its source data in Population.</p>'
   for(const d of plans){
     const r=d.release, v=d.details
     const tools=r?(!d.issue?btn('rq_export',d.id)+(r.exports.length&&!r.receipt?btn('rq_receipt',d.id):''):'')+btn('rq_reopen',d.id):d.issue?'':btn('rq_sign',d.id)
     html+=row(d.name+' · '+d.period,d.segment+' · '+(d.compiled?'Calculated measures':'Plan-supplied measures'),tools,d.issue||(r?(r.receipt?'Receipt recorded':'Approved for internal download'):'Ready for approval'))
     if(r)html+=more('Approval and handoff history',r)
     if(d.filings){
       if(d.operator&&r&&!d.issue&&r.exports.length)html+=btn('reg_stage',d.id)
       for(const f of d.filings){
         const key=d.id+'|'+f.id
         let actions=''
         if(d.reviewer&&!d.issue&&f.state==='Staged')actions+=btn('reg_approve',key)
         if(d.reviewer&&!d.issue&&f.state==='Approved')actions+=btn('reg_publish',key)
         if(d.operator&&['Staged','Approved'].includes(f.state))actions+=btn('reg_cancel',key)
         if(d.operator&&!['Staged','Cancelled','Accepted','Rejected','Partial'].includes(f.state))actions+=btn('reg_response',key)
         html+=row(f.manifest.route+' · '+f.manifest.format,f.manifest.filename+' · '+f.manifest.count+' items',actions,f.state==='Handoff'?'File released · awaiting response':f.state)+more('Filing details and responses',f)
       }
     }
     if(risk){
       html+=populationPanel(d,{btn,row,metrics,usd})
       html+=metrics({'Differences':v.calculation?v.variance_count:'No run','Net RAF difference':v.net_delta==null?'—':(v.net_delta/10000).toFixed(4)})
       if(v.calculation)html+=more('Member scores · units of 0.0001 RAF',v.score_rows)
       html+=more('Separate scenarios · never sum estimates',v.scenarios.map(x=>x.model+' · mean RAF '+x.mean_raf+' · '+usd(x.opportunity_cents)).join('\n'))
     }else{
       html+=dashboard.measures(v.current)
       for(const [i,q] of v.current.entries()){
         const a=v.baseline[i]
         html+=row(q.provider+' · '+q.measure,a.met+' → '+q.met+' met of '+q.eligible+' eligible · '+q.excluded+' excluded · '+q.gaps+' gaps','',q.bps==null?'No denominator':q.bps/100+'%')
       }
     }
     const tasks=d.tasks.filter(x=>rqFilter==='All'||rqFilter===x.state||rqFilter===x.kind||(rqFilter==='No historical match'&&x.kind==='Discovery'&&!x.signal.prior_years.length)||(rqFilter==='Overdue'&&x.overdue)||(rqFilter==='Outstanding'&&x.state!=='Reviewed'))
     for(const x of tasks.sort((a,b)=>(a.due||'z').localeCompare(b.due||'z'))){
       const key=d.id+'|'+x.id
       const tools=r?'':x.state==='Submitted'?btn('rq_review',key):(x.state==='Assigned'?btn('rq_propose',key):'')+btn('rq_assign',key,x.state==='Open'?'Assign':'Reassign')
       const extra=x.comparison?' · RAF difference '+(x.comparison.delta/10000).toFixed(4):x.observed?' · '+x.observed:''
       html+=row(x.member+' · '+x.kind+' · '+x.target,x.provider+extra+(x.owner?' · '+x.owner+' · Due '+x.due:''),tools,[x.state,x.overdue?'Overdue':'',x.suppressed?'Do not contact':''].filter(Boolean).join(' · '))+more('Review evidence and history',x)
       if(x.signal)html+=populationCase(d,x,key,{row,btn,usd})
     }
     if(!tasks.length)html+='<p>No matching review items.</p>'
   }
 }
 if(tab==='Population'&&s.populations){
   section('Risk and quality','Compare supplied model scenarios and measure results. Review historical signals before assigning chart retrieval. No patient messages or payer filings are sent.',btn('plan_load')+btn('rq_import'))
   html+='<label>Prioritization scenario <select id="iqModel">'+['V24','Blend 1','Blend 2','V28'].map(k=>'<option '+(k===model?'selected':'')+'>'+k+'</option>').join('')+'</select></label>'
   for(const d of s.populations){
     html+=row(d.plan+' · '+d.period,d.segment+' · '+d.versions+' · Benchmark '+d.source+' '+d.benchmark/100+'%',d.pending?btn('plan_review',d.id):btn('plan_follow',d.id))
     if(d.input_review)html+=more('Measurement rules and source events',d.input_review)
     if(d.pending){html+=more('Review cohort before approval',d.members);continue}
     html+=row('Evidence for '+d.plan,'Service year '+d.service_year+' · Use Charts to verify sources and IQ to review links.',btn('iq_link',d.id)+btn('iq_reference',d.id),d.reference_status||'Plan baseline')
     if(d.evidence_counts)html+=more('Evidence outcomes by link',d.evidence_counts)
     if(d.period==='2026'&&d.segment==='Medicare Advantage'&&d.fingerprint){
       const latest=d.runs.at(-1)
       html+=row('CMS-HCC V28 · 2026','Plan digest '+d.fingerprint,!latest||latest.decision==='Return'?btn('iq_scores',d.id):!latest.decision?btn('iq_reconcile',d.id):'',latest?.decision||'Awaiting reconciliation')
       for(const run of d.runs)html+=more(run.results.filter(x=>x.delta!==0).length+' differing scores · units of 0.0001 RAF',run)
     }
     html+=metrics({'Members':d.kpi.Members,'Not seen':d.kpi['Not seen'],'Measure gaps':d.kpi['Measure gaps'],'Provider flags':d.kpi['Provider flags']})+more('Executive measures',d.kpi)
     html+='<h2>Provider comparisons</h2>'+d.quality.map(q=>row(q.provider+' · '+q.measure,q.met+' of '+q.eligible+' met · '+(q.bps==null?'No denominator':q.bps/100+'%')+' · '+q.excluded+' excluded'+(q.peer_n?' · Peer '+q.peer_bps/100+'% of '+q.peer_n+' eligible':''),'',q.review?'Review gap':'')).join('')
     html+='<h2>Retrieval queue</h2>'
     html+=[...d.queue].sort((a,b)=>b.amount[model]-a.amount[model]).map(m=>row(m.member+' · '+m.state,m.provider+' · '+usd(m.amount[model])+' estimated · '+(m.not_seen?'No visit recorded':'Seen')+' · Prior categories to review '+(m.recapture.join(', ')||'none')+' · Historical event rate '+(m.event_rate==null?'unknown':m.event_rate+'%')+' · Experimental next-event estimate '+(m.estimate==null?'insufficient history':m.estimate+'% across '+m.training+' prior observations'),'',m.state==='Do not contact'?'Suppressed':'')+more('Quality review priorities',m.priority)+(m.evidence?more('Linked reviews',m.evidence):'')).join('')||empty
   }
 }
 if(tab==='Executive'&&s.executive){
   const x=s.executive
   section('Executive dashboard','Internal workspace only. Pipeline is proposed monthly value. Financial results use the latest recorded period.')
   html+=metrics({'Qualified accounts':x.qualified,'Open monthly pipeline':usd(x.open_monthly),'Past close date':x.overdue,'Onboarding holds':x.onboarding_holds})
   html+=x.finance?metrics({'Month':x.finance.period,'Recognized revenue':usd(x.finance.revenue),'Delivery cost':usd(x.finance.cost),'Profit':usd(x.finance.profit)}):'<p>No monthly financial results recorded.</p>'
   section('Operations and infrastructure','Effective mode · '+x.mode+' · '+x.issues.length+' open issues')
   html+=x.checks.map(c=>row(c.label,c.observed+' · target '+c.target,'',c.status)).join('')+more('Operating holds',x.issues)
   section('Compliance and onboarding','Payer verification · '+x.payer)
   html+=more('Outstanding workspace checks',x.practice_missing)
 }
 if(tab==='Outreach'&&s.outreach){
   section('Business development','Business information only. Outreach requires human review. No messages are sent.',btn('lead_import')+btn('lead_add'))
   html+=metrics({'Accounts':s.outreach.length,'Review due':s.outreach.filter(l=>l.due_now).length,'Qualified':s.executive.qualified,'Open monthly':usd(s.executive.open_monthly)})
   if(s.executive.partners) html+=metrics(Object.fromEntries(Object.entries(s.executive.partners).map(([key,v])=>[key+' design pilots',v.active+' / '+v.target])))
   if(s.executive.last_import)html+=more('Latest import',s.executive.last_import)
   for(const l of [...s.outreach].sort((a,b)=>(a.due||'z').localeCompare(b.due||'z')||(b.score||0)-(a.score||0))){
      const tools=l.due?btn('lead_step',l.id)+btn('lead_demo',l.id)+(['Research','Contacted','Discovery','Scoped'].includes(l.stage)?btn('lead_deal',l.id):'')+(l.deal?btn('lead_check',l.id)+btn('lead_verify',l.id):''):''
      html+=row(l.company+' · '+l.stage,[l.track,l.owner,l.due,l.score===undefined?'Unscored':'Fit '+l.score+'/100',l.deal?usd(l.deal.monthly)+'/month':''].filter(Boolean).join(' · '),tools,l.due_now?'Review due':'')
      if(l.deal)html+=more('Onboarding and evidence',{missing:l.pending,records:l.evidence||[],proposal:l.deal})
      if(l.demo)html+=more('Synthetic demonstration · no customer data',l.demo)
      if(l.profile)html+=more('Qualification inputs',l.profile)
      if(l.draft)html+=more('Draft introduction',l.draft)
      html+=more('Activity',l.history)
   }
   if(!s.outreach.length)html+=empty
 }

 if(tab==='Practice'&&practice.steps){
   cfg.forms.practice_evidence=['Attach evidence reference','step|Onboarding check|'+practice.steps.join('/'),'reference|Approved record reference','expires|Expiration|date']
   section('Practice onboarding','One isolated practice per deployment. Onboarding references help track work. Signed production acceptance remains mandatory.',practice.brand?btn('practice_evidence')+btn('practice_cost'):btn('practice_setup'))
   const cert=s.certification
   if(cert)html+=row('Payer acceptance',cert.at?'Last refresh '+new Date(cert.at*1000).toISOString():'No verified route',state.demo?'':btn('cert_refresh'),cert.issue||('Permit through '+cert.expires+' (exclusive)'))+more('Transaction status',cert.channels)
   if(!practice.brand){$('brand').textContent=cfg.brand;document.documentElement.style.setProperty('--accent',cfg.accent)}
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
 if(tab==='Reviews' && s.review_runs){
   const labels={Encounter:'2027 encounter evidence',Authorization:'Prior authorization timing',Audit:'Independent risk comparison',Migration:'Migration and contract reconciliation',Medicaid:'Medicaid renewal checks',Integrity:'Payment discrepancies',Governance:'Model safety and drift',Budget:'Global budget forecast',Agency:'Public program reconciliation',Partner:'Partner branding and fees'}
   section('Review center','Review only. Use authorized pseudonymous inputs. No clinical updates, coverage determinations, claims or payments are sent. An independent review records evidence only. Reviewed branding applies to this workspace.')
   html+=metrics({'Assessments':s.review_runs.length,'Awaiting review':s.review_runs.filter(r=>r.status==='Pending').length,'Withdrawn':s.review_runs.filter(r=>r.status==='Withdrawn').length})
   html+='<h2>New assessment</h2>'
   for (const k of Object.keys(s.review_examples)){
     html+=row(labels[k],'Download the fictional example for the expected format.',btn('review_run',k,'Start')+btn('review_sample',k,'Example'))
   }
   html+='<h2>Results and review history</h2>'
   for(const r of s.review_runs){
     const tools=(r.status==='Pending'?btn('review_verify',r.id,'Verify'):'')+(r.status!=='Withdrawn'?btn('review_revoke',r.id,'Withdraw'):'')+btn('review_export',r.id,'Export')
     html+=row(labels[r.kind]||'FHIR capabilities',r.day+' · '+r.id,tools,r.status)+more('Review findings',r.result)+more('Evidence trail',{...r,result:undefined})
   }
   if(!s.review_runs.length)html+=empty
 }
 if(tab==='Connections'){
   section('EHR connections','Named FHIR endpoint profiles for active ExplanationOfBenefit reads. Administrators provision each connection. Validate vendor access and scopes before use.')
   if(state.experience.admin)html+='<section class="viz" id="interop"></section>'
   if(s.ehr_routes){
     const entries=Object.entries(s.ehr_routes).sort(([a],[b])=>Number(s.integrations.includes(b))-Number(s.integrations.includes(a)))
     html+='<h2>Endpoint readiness</h2><p>Aliases are configuration choices. A capability statement alone does not verify a connection. Check results under Reviews.</p>'
     html+=entries.map(([n,g])=>row(n,g+' · '+(s.integrations.includes(n)?'Configured':'Unconfigured'),s.integrations.includes(n)?btn('review_probe',n,'Check capabilities')+btn('connector',n,'Fetch EOB'):'')).join('')
   }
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
 experience.page(tab)
}
window.switchPage=name=>{
 if(!dashboard.pages.includes(name))return
 if(tab!==name)rqFilter='All'
 tab=name;view();render();dashboard.close();window.scrollTo(0,0);$('content').focus({preventScroll:true})
}
$('products').onclick=e=>{const t=e.target.closest('[data-tab]');if(t)switchPage(t.dataset.tab)}
let sampleDisc='PT'
$('workspace').addEventListener('change',e=>{if(e.target.id==='rqFilter'){rqFilter=e.target.value;view()}if(e.target.id==='iqModel'){model=e.target.value;view()}if(e.target.id==='sampleDisc')sampleDisc=e.target.value})
$('workspace').onclick=async e=>{
 let {op,key}=e.target.dataset
 if(!op)return
 if(op==='navigate'){switchPage(key);return}
 if(op==='open'){dashboard.open(key);return}
 if(['example','metrics','fees'].includes(op)){
 const data=op==='example'?[{name:'LINE-001',specialty:'Physical therapy',payer:'Sample Plan',procedure:'TEST1',service:'2026-01-01',units:'2',paid:'110',responsibility:'20',other:'0',balance:'0'}]:op==='metrics'?state.suite.benchmarks:state.suite.claims.flatMap(c=>c.entries.map(x=>({...x,claim:c.name})))
 download('MedOps-'+op+'.json',JSON.stringify(data,null,2));return
 }
 if(op==='review_sample'){download(key+'-example.json',JSON.stringify(state.suite.review_examples[key],null,2));return}
 if(op==='review_export'){download('Review-'+key+'.json',JSON.stringify(state.suite.review_runs.find(x=>x.id===key),null,2));return}
 let sample=null
 if(op==='review_run'&&state.demo)sample=state.suite.review_examples[key]
 if(tab==='Specialties' && state.demo && ['publish_rule','profile_add','episode_add','visit_add'].includes(op)){
    const data=await fetch('/specialty-examples.json').then(r=>r.json())
    sample=data[sampleDisc][op]
 }
 if(state.demo&&['rq_import','iq_library','iq_chart','plan_load'].includes(op)){
    sample=(await fetch('/review-examples.json').then(r=>r.json()))[op]
    if(op==='iq_chart')sample.claim=state.suite.claims.find(x=>x.id===key).name
 }
 show(op)
 if(op==='review_run'){
   const input=document.createElement('input');input.type='hidden';input.name='kind';input.value=key;$('inputs').append(input)
   form.querySelector('h2').textContent=key+' review'+(state.demo?' · fictional example':'')
 }
 if(['pi_close','pi_refer'].includes(op)){
  const [plan,task]=key.split('|');key=plan
  const i=document.createElement('input');i.type='hidden';i.name='task';i.value=task;$('inputs').append(i)
 }
 if(op.startsWith('reg_')){
    const [plan,filing]=key.split('|');key=plan
    for(const [name,value] of Object.entries({product:tab,filing:filing||''})){
       const input=document.createElement('input');input.type='hidden';input.name=name;input.value=value;$('inputs').append(input)
    }
 }
 if(op.startsWith('rq_')&&op!=='rq_import'){
   let [plan,task]=key.split('|')
   key=plan
   for(const [name,value] of Object.entries({task:task||'',product:tab})){
     const i=document.createElement('input');i.type='hidden';i.name=name;i.value=value;$('inputs').append(i)
   }
   if(op==='rq_assign')form.elements.owner.value='@me'
   if(op==='rq_propose'){
     const d=state.suite.pathways.find(x=>x.id===plan&&x.product===tab)
     const x=d.tasks.find(z=>z.id===task)
     const refs=state.suite.iq.links.filter(z=>z.plan===plan&&z.member===x.member&&z.target===x.target&&z.product===tab&&z.state==='Accept evidence')
     const choices=['No change','Unable to verify']
     if(refs.length)choices.push('Evidence confirmed')
     if(x.kind==='Variance')choices.push('Variance explained')
     if(x.kind==='Measure'&&d.compiled)choices.push('New observation')
     const field=form.elements.result
     field.replaceChildren(new Option('Choose…',''),...choices.map(v=>new Option(v,v)))
     field.onchange=()=>{form.elements.reference.value=field.value==='Evidence confirmed'?refs[0].id:''}
     form.elements.reference.placeholder='{"id":"new1","event":"CHECK","day":"2025-04-02"}'
   }
 }
 if(op==='iq_link'){
   const input=form.elements.chart, select=document.createElement('select')
   select.name='chart';select.required=true;select.add(new Option('Choose verified chart',''))
   for(const c of state.suite.intelligence.charts)if(c.state==='Verified'&&(!c.audit||c.audit.result==='Supported'))select.add(new Option(c.claim+' · '+c.service+' · '+c.source+' · '+c.id,c.id))
   input.replaceWith(select)
 }
 if(op==='iq_code'){
   const chart=state.suite.intelligence.charts.find(x=>x.id===key)
   const area=form.elements.packet
   area.value=JSON.stringify(chart.spans.map(()=>'Query'))
   const guide=document.createElement('pre')
   guide.textContent='Choose Supported, Unsupported, Query or Context for each span.\n'+chart.spans.map((v,i)=>(i+1)+'. '+v.code+' page '+v.page+' offset '+v.offset+(v.caution?' (context only)':'')).join('\n')
   area.before(guide)
   const attach=document.createElement('input')
   attach.type='file';attach.accept='.json';attach.setAttribute('aria-label','Open original packet locally')
   const preview=document.createElement('div')
   preview.textContent='Compare the source in the EHR or choose the original chart packet for a local, digest-checked view. Patient text stays in the browser during preview.'
   attach.onchange=async()=>{
     preview.replaceChildren()
     try{
       const source=JSON.parse(await attach.files[0].text())
       const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(source.body))
       const hex=Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('')
       if(hex!==chart.digest||source.claim!==chart.claim||source.source!==chart.source)throw Error()
       const pages=source.body.split('\f')
       preview.textContent='Source digest verified'
       for(const v of chart.spans){
         const chars=Array.from(pages[v.page-1]),p=v.offset
         const line=document.createElement('p'),mark=document.createElement('mark')
         mark.textContent=chars.slice(p,p+v.length).join('')
         line.append(v.code+' · '+chars.slice(Math.max(0,p-65),p).join(''),mark,chars.slice(p+v.length,p+v.length+65).join(''))
         preview.append(line)
       }
     }catch{preview.textContent='Document mismatch or invalid file. Review the original record.'}
   }
   area.parentElement.before(attach,preview)

 }
 if(sample){
    if(op==='publish_rule'){
      for(const [k,v] of Object.entries(sample)){if(form.elements.namedItem(k))form.elements.namedItem(k).value=v;else{const field=document.createElement('input');field.type='hidden';field.name=k;field.value=v;$('inputs').append(field)}}
    }else form.elements.packet.value=JSON.stringify(sample,null,2)
 }
 if(op==='contract_advanced')action='publish_rule'
 const input=document.createElement('input');input.type='hidden';input.name=op==='connector'?'connection':'id';input.value=key;$('inputs').append(input)
 if(['review_run','lead_import','profile_add','episode_add','visit_add','pi_import','audit_batch','slo_import','reg_stage','reg_response','rq_import','iq_model','iq_reference','iq_release','iq_scores','iq_chart','iq_library','plan_load'].includes(op)){
  const file=document.createElement('input');file.type='file';file.accept='.json'
  file.onchange=async()=>{if(file.files.length)form.elements[op==='audit_batch'?'batch':'packet'].value=await file.files[0].text()}
  $('inputs').prepend(file)
 }
}
document.querySelector('nav').addEventListener('click',()=>{switchPage('Claims');requestAnimationFrame(()=>$('panel').scrollIntoView({block:'start'}))},true)
view()
})()
