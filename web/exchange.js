;(async function(){
 const button=$('ediBtn')
 async function call(data){
   const headers={'Content-Type':'application/json'}
   if(token)headers.Authorization='Bearer '+token
   const res=await fetch('/edi',{headers,cache:'no-store',method:data?'POST':'GET',body:data?JSON.stringify(data):undefined})
   if(!res.ok)throw Error((await res.json().catch(()=>({}))).error||'Exchange unavailable ('+res.status+')')
   return res.json()
 }
 async function show(){
   const panel=$('panel')
   const {files,signed,credits}=await call()
   panel.innerHTML='<h2>X12 exchange</h2><p>Receipts do not establish payer acceptance. Review the reply before proceeding.</p><input type="file" aria-label="X12 file"><p role="status"></p>'
   const input=panel.querySelector('input')
   function add(parent,label,fn){
     const b=document.createElement('button')
     b.textContent=label
     b.onclick=async()=>{
       b.disabled=true
       try{await fn()}catch(e){panel.querySelector('[role=status]').textContent=e.message}
       finally{b.disabled=false}
     }
     parent.append(b)
   }
   for(const op of ['stage','receive'])add(panel,op==='stage'?'Stage outbound':'Import inbound',async()=>{
     if(!input.files.length)throw Error('Select a file')
     await call({action:op,x12:await input.files[0].text()})
     await show()
   })
   if(signed){
     panel.querySelector('[role=status]').textContent='Bank credits · '+(credits.matched||0)+' matched · '+(credits.waiting||0)+' waiting · '+(credits.review||0)+' for review'
     add(panel,'Import signed bank file',async()=>{
       if(!input.files.length)throw Error('Select a signed file')
       const {payload,signature}=JSON.parse(await input.files[0].text())
       await call({action:'bank_batch',payload,signature})
       await show()
     })
   }
   add(panel,'Refresh',show)
   for(const f of files){
     const row=document.createElement('article')
     const info=document.createElement('p')
     info.textContent=f.kind+' · '+f.state+' · '+f.id.slice(0,10)+(f.bank?' · deposit '+f.bank:'')
     row.append(info)
     const run=async(op,extra={})=>{await call({action:op,id:f.id,...extra});await show()}
     add(row,'Download for review',async()=>{
       const data=await call({action:'download',id:f.id})
       const link=document.createElement('a')
       link.download=f.id+'.json'
       link.href=URL.createObjectURL(new Blob([JSON.stringify(data)],{type:'application/json'}))
       link.click()
       setTimeout(()=>URL.revokeObjectURL(link.href),10000)
     })
     if(f.state==='pending')add(row,'Approve and queue',()=>{if(confirm('Reviewed file and verified delivery route?'))return run('approve')})
     if(['pending','blocked','queued'].includes(f.state))add(row,'Cancel',()=>run('cancel'))
     if(['uncertain','review','sending'].includes(f.state))for(const outcome of ['confirmed','not_received'])
       add(row,outcome==='confirmed'?'Confirm delivery':'Confirm nonreceipt',()=>{
         const ticket=prompt('Enter verified partner evidence ticket for '+outcome)
         if(ticket)return run('reconcile',{ticket,outcome})
       })
     if(!signed&&f.kind==='835'&&f.state==='received')add(row,'Match bank deposit',async()=>{
       const data={}
       for(const [key,label] of Object.entries({deposit:'Unique bank deposit ID',origin:'Originator ID',trace:'EFT trace number',amount:'Deposit amount in cents'})){
         data[key]=prompt(label)
         if(!data[key])return
       }
       await call({action:'match_bank',id:f.id,...data})
       panel.querySelector('[role=status]').textContent='Deposit matched. Review remittance before allocation.'
     })
     if(f.kind==='835'&&f.state==='received')add(row,'Review remittance' ,async()=>{
       action='remit'
       await sync({id:f.id})
     })
     panel.append(row)
   }
   panel.scrollIntoView()
 }
 button.onclick=()=>show().catch(e=>{$('panel').textContent=e.message})
 try{await call();button.hidden=false}catch{}
})()
