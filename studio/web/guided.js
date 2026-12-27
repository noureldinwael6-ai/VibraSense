// Guided and advanced views share device actions and result-bound reports.
import {trialPanel,fluidPanel} from './damping.js'

export function createGuide({S,api,esc,num,cp,button,field,block,pageTitle,callout}){
 const on=()=>document.documentElement.dataset.mode==='guided'
 const page=(p,title,text,icon)=>`<button class="task-choice" data-page="${p}"><span aria-hidden="true">${icon}</span><strong>${title}</strong><small>${text}</small><b>Start →</b></button>`
 const btn=(label,act,extra='')=>'<button type="button" class="btn btn-outline btn-sm" data-guide="'+act+'" '+extra+'>'+esc(label)+'</button>'
 const fmt=(v,unit='')=>Number.isFinite(v)?cp(v)+' '+unit:'Unavailable'
 const metric=(title,v)=>'<div><small>'+esc(title)+'</small><b>'+esc(v)+'</b></div>'
 let pending=null, current=0
 function sync(){
   if(!pending)pending=api('/bench/action','POST',{action:'guided_index'}).finally(()=>{pending=null})
   return pending
 }
 function home(){
   return pageTitle('GUIDED WORKSPACE','What would you like to do?','Studio saves each trial on this computer and checks your reference data automatically.')+
    '<section class="expo-entry"><div><b>Exhibition</b><p>Check a known sample, test an unknown or replay recorded motion.</p></div><button class="btn btn-primary" data-page="exhibition">Open exhibition →</button></section>'+
    '<div class="task-choices">'+
    page('test','Test an unknown fluid','Measure a sample and see its estimated viscosity.','◉')+
    page('known','Calibrate with a standard','Record a fluid with an independently known viscosity.','◇')+
    page('simulation','Run a simulation','Try a viscosity and watch the sphere move. No device needed.','∿')+'</div>'+
    '<section class="card"><div class="row-between"><h2>Saved work</h2>'+btn('Refresh files','scan')+'</div><div id="auto-library" role="status">Checking local recordings and calibrations…</div></section>'+
    '<div id="guided-review" aria-live="polite"></div>'+
    '<details class="details"><summary>Save a backup or find my data</summary><p id="profile-folder"></p><a class="btn btn-outline" href="/api/backup/full" download>Download full data backup</a><p>Includes the experiment files, database, calibration revisions and replay analyses. Finish recording first. Keep a copy on a second drive.</p></details>'+
    '<p class="small">Use Advanced for sensor tools, manual holds, calibration approval and full model settings. <a href="/web/release.html">Firmware and setup</a></p>'
 }
 function steps(step){
   return '<ol class="simple-steps">'+['Sample','Record','Results'].map((t,i)=>'<li '+(i===step?'aria-current="step"':'')+'><b>'+(i<step?'✓':i+1)+'</b> '+t+'</li>').join('')+'</ol>'
 }
 function header(known,phase){
   return pageTitle(known?'REFERENCE FLUID':'UNKNOWN FLUID',
    phase===2?'Your results':phase===1?'Record the motion':known?'Calibrate with a known fluid':'Test an unknown fluid',
    phase===2?'Your recording is saved. Check the result before repeating.':phase===1?'Keep the sphere immersed and clear of the vessel.':known?
    'Use a reference viscosity at the test temperature. If you do not know it, choose Test fluid.':'Enter the measured density. Studio will check saved references and simulations for you.',
    phase&&!S.status.busy?button('New sample','new-session','outline'):'')+steps(phase)
 }
 function form(known){
   const state=S.status||{}, example=state.demo
   const rig=localStorage.getItem('vs_m3_setup')||'prototype-1'
   return header(known,0)+
    '<section class="card simple-form">'+(!state.connected?'<div class="guide-connect"><b>Connect the ESP32 or try Demo before recording.</b> '+button('Connect or try Demo','open-connect')+'</div>':'')+
    '<div class="form-row">'+field(known?'Reference fluid name':'Sample name','sample-name','text','','','required maxlength="90" placeholder="e.g. Sample 1"')+
    field('Density (kg/m³)','sample-density','number',example?1000:'',example?'Practice value':'From an independent measurement','step="any" min="0" required')+'</div>'+
    (known?'<div class="form-row">'+field('Known viscosity (cP)','reference-cp','number','','At this temperature','min="0.000001" step="any" required')+
    field('Reference source','reference-source','text','','Certificate, instrument or published correlation','required')+'</div>':'')+
    '<div class="form-row">'+field('Planned stretch (mm)','sample-stretch','number',12,'Measure from rest. Check clearance first.','min="4" max="45" step="any" required')+
    '<div class="form-field"><label for="sample-apparatus">Apparatus</label><select id="sample-apparatus">'+
    S.apparatus.map(a=>'<option value="'+esc(a.id)+'" '+(a.id===rig?'selected':'')+'>'+esc(a.name)+'</option>').join('')+
    '</select><div class="helptext">Use the 60 g setup only if it matches your instrument.</div></div></div>'+
    '<input type="hidden" id="post-seconds" value="20"><details><summary>Optional temperature, uncertainty and notes</summary><div class="form-row">'+
    field('Thermometer (°C)','sample-temp','number','','Sample context','step="any"')+
    field('Density uncertainty (kg/m³)','density-uncertainty','number','','If independently known','min="0" step="any"')+'</div>'+
    field('Notes','sample-notes')+'</details><div class="controls">'+button('Save sample and continue →','create-sample','primary',!state.connected||state.busy?'disabled':'')+
    '<span class="small">Recording starts in the next step.</span></div></section>'+
    (known?'<p>Each standard stays in your library. Studio checks compatible releases as you add fluids. For formal calibration approval, use the <a href="/web/hub.html">Calibration hub</a>.</p>':'')
 }
 function ready(e){
   const st=S.status,caps=st.identity?.capabilities||[]
   return on()&&st.connected&&!st.demo&&e.method==='direct'&&!e.metadata.enhanced&&
     ['MOTION1','RAW1','EVID1','HOLD2'].every(x=>caps.includes(x))&&!st.busy&&!st.can_recover&&!['LIVE','STOPPED'].includes(st.raw?.state)&&!['ARMED','RECORDING'].includes(st.device?.state)
 }
 function prepare(e,sum){
   const mark=e.metadata.release_mm
   return header(e.kind==='known',1)+block(esc(e.label)+' · '+num(e.density,2)+' kg/m³',e.metadata.exhibition?sum.trials.length+' recorded attempts · confirm free releases in Exhibition':sum.trials.length+' saved attempts · '+sum.accepted+' of '+e.target_trials+' accepted physical releases',
    '<div class="easy-setup"><div><ol class="easy-directions"><li><strong>Start at rest.</strong> Let the ball hang freely. Press Start recording.</li>'+
    '<li><strong>Wait for “Pull down”.</strong> Move to your ruler mark and hold.</li>'+
    '<li><strong>Let go when the PC says “Release now”.</strong> Stay clear until Studio saves the trial. If it slips early, let the recording finish.</li></ol>'+
    field('Confirmed ruler mark below rest (mm)','motion-mm','number','',e.metadata.exhibition?'Required. Measure 30 mm below the independent rest position.':'Planned '+num(mark,2)+' mm. Leave blank if unmeasured.','min="3" max="45" step="any"')+
    '<label><input type="checkbox" id="guide-sound"> Sound cues · one beep to pull, two to release</label><p class="small" id="sound-status" role="status">Turn on to hear a test beep. Follow the screen if audio is unavailable.</p>'+
    '<div class="controls">'+button('Start recording','smart-start')+button('Change sample','back-step','outline')+'</div></div>'+
    '<canvas class="guide-art" data-phase="rest" data-stroke="'+esc(mark)+'" data-mount="bottom" width="688" height="510" aria-label="Resting position and bottom-mounted sensor"></canvas></div>'+
    '<p class="small">The PC detects the hold and return. Recording continues for 20–60 seconds after release. Keep USB connected.</p>')
 }
 function trace(row){
   const points=row.trace?.filter(p=>p.length>=2&&Number.isFinite(p[0])&&Number.isFinite(p[1]))
   if(!points||points.length<2)return ''
   const lo=Math.min(...points.map(p=>p[1])), hi=Math.max(...points.map(p=>p[1]))
   const start=points[0][0],duration=points.at(-1)[0]-start
   if(!(duration>0&&hi>lo))return ''
   const x=t=>(8+784*(t-start)/duration).toFixed(2)
   const line=points.map(p=>x(p[0])+','+(108-100*(p[1]-lo)/(hi-lo)).toFixed(2)).join(' ')
   const tick=Number.isFinite(row.release_s)?'<path stroke="#b46010" stroke-width="2" stroke-dasharray="5 3" d="M'+x(row.release_s)+' 4v108"/>':''
   return '<figure class="motion-spark"><figcaption><b>Selected trial · magnetic response</b> '+fmt(duration,'s')+' · '+fmt(lo)+' to '+fmt(hi,'projected counts')+(tick?' · orange line marks release':'')+'</figcaption>'+
    '<svg viewBox="0 0 800 116" preserveAspectRatio="none" role="img" aria-label="Recorded magnetic projection over time">'+tick+
    '<polyline points="'+line+'" stroke="#087973" stroke-width="1.6" vector-effect="non-scaling-stroke" fill="none"/></svg></figure>'
 }
 function controls(out){
   const u=out.unified,tip=u.interpretation||{}, q=tip.water_check,curve=tip.standards, t=out.trial
   const estimate=u.dynamic_cP, batch=u.batch||{}
   const repeats='<div class="guide-values">'+metric('Saved attempts',out.counts.saved)+
     metric('Originally accepted',out.counts.originally_accepted)+metric('Usable for comparison',u.trial_review.comparisons)+'</div>'+
     (batch.count?'<p><b>Repeatability of preliminary estimates</b> · '+batch.count+' compatible releases. Mean '+fmt(batch.mean_cP,'cP')+
     ', sample SD '+fmt(batch.sample_sd_cP,'cP')+', CV '+fmt(batch.cv_percent,'%')+'. This checks scatter only.</p>':'')
   const summary=estimate?(u.validated?'Calibrated viscosity':'Estimated viscosity · preliminary'):'Viscosity unavailable'
   const instruction=u.validated?u.action:tip.next_step||u.action
   const selected=u.validated?'In-scope calibration':batch.median_cP?'Median of compatible releases':'Selected release'
   const guidance=(q?'<p>Subtracting the air loss gives '+fmt(q.net_per_s,'1/s')+'. Multiplying by the historical air–water slope of '+fmt(q.slope_cP_s,'cP·s')+' gives '+fmt(q.comparison_cP,'cP')+'. A change of 0.01/s in decay shifts this comparison by '+fmt(q.change_for_001_per_s,'cP')+'. '+esc(q.note)+'</p>':'')
   const relationship=curve?'<p><b>'+esc(curve.levels)+' compatible reference levels</b> · '+esc(curve.action)+'</p>'+
    (curve.comparison_cP?'<p>Independent reference levels give '+fmt(curve.comparison_cP,'cP')+' by '+esc(curve.selected)+' interpolation. '+esc(curve.scope)+'</p>':''):''
   const extras=t.role==='standard'?'<p><strong>Reference entered · '+fmt(t.reference_cp,'cP')+'</strong> · '+esc(t.reference_source)+
    (tip.comparison_error_pct==null?'':' · Selected comparison differs by '+fmt(tip.comparison_error_pct,'%'))+'</p><p>The saved standard is checked against other fluids. Calibration approval stays separate.</p>':''
   return '<section class="guide-report"><div class="guide-lead"><small>'+summary+'</small><h2>'+(estimate?fmt(estimate,'cP'):'Check this trial')+'</h2>'+
     '<p>'+esc(selected)+' · '+esc(t.fluid)+' · '+esc(u.reliability)+'</p>'+
     (u.range_cP?'<p>'+(u.validated?'Indicative range':'Simulation range')+' '+cp(u.range_cP[0])+' – '+cp(u.range_cP[1])+' cP. '+(u.validated?'':'This spread does not establish measurement accuracy.')+'</p>':'')+
     (u.conditional_setup?'<p><strong>Assumes the 60 g bottom-mounted apparatus. The recorded setup is unverified.</strong></p>':'')+'</div>'+
     '<div class="guide-values">'+metric('Temperature',fmt(u.temperature_C,'°C'))+metric('Density',fmt(u.density_kg_m3,'kg/m³'))+metric('Kinematic viscosity',fmt(u.kinematic_cSt,'cSt'))+
     metric('Frequency',fmt(tip.frequency_hz,'Hz'))+metric('Decay rate',fmt(tip.decay_per_s,'1/s'))+metric('Release time',fmt(tip.release_s,'s'))+'</div>'+
     extras+repeats+trace(t)+'<div class="guide-advice"><b>Next step</b> '+esc(instruction)+'</div>'+
     (u.warnings.length?'<details class="details" '+(u.validated?'':'open')+'><summary>What limits this result?</summary><ul>'+u.warnings.map(w=>'<li>'+esc(w)+'</li>').join('')+'</ul></details>':'')+
     '<div class="controls">'+(u.trial_review.comparisons>=3&&!u.confirmed||u.status==='confirm_sample'?btn('Confirm same specimen and combine compatible trials','combine'):'')+
     '<a class="btn btn-outline btn-sm" href="/api/bench/export/'+encodeURIComponent(out.id)+'?kind=csv">Results CSV</a>'+
     '<a class="btn btn-outline btn-sm" href="/api/bench/export/'+encodeURIComponent(out.id)+'">Full report JSON</a></div>'+
     '<section class="guide-ai"><h3>Analysis assistant</h3><p>Studio checked the recorded signal, calibration evidence and physical model on this PC.</p>'+
     '<div class="guide-values">'+metric('Amplitude half-life',fmt(tip.half_life_s,'s'))+metric('Drag model',fmt(tip.physics_cP,'cP'))+metric('Air–water comparison',fmt(q?.comparison_cP,'cP'))+'</div>'+
     guidance+relationship+'<div class="controls">'+['How does motion predict viscosity?','Why did this trial fail?','What should I do next?'].map(label=>btn(label,'question','data-q="'+esc(label)+'"')).join('')+
     '</div><form class="guide-query"><label>Ask about this recording<input class="form-input" style="width:100%" required maxlength="320" placeholder="What could cause the scatter between trials?"></label>'+
     '<div class="controls"><button class="btn btn-primary btn-sm">Ask</button>'+btn('Find local research','question','data-q="Find local research"')+
     '<button class="btn btn-outline btn-sm" type="button" hidden data-cancel>Cancel answer</button></div></form>'+
     '<label><input type="checkbox" class="use-model"> Also ask local AI to highlight verified findings</label>'+
     '<div class="local-options" hidden><label>AI on this PC <select><option value="">Bundled Qwen</option></select></label> <small role="status"></small></div>'+
     '<div class="guide-answer" role="status"></div></section>'+
     trialPanel(u)+fluidPanel(u)+'<div class="controls"><a class="btn btn-outline" href="/web/bench.html?trial='+encodeURIComponent(t.key)+'">All graphs, model details and AI tools</a></div></section>'
 }
 function cards(list){
   return list.map(c=>'<div><b>'+esc(c.title)+'</b><p>'+esc(c.text)+'</p><p>'+c.facts.map(f=>esc(f.label+' '+f.value+' '+f.unit)).join(' · ')+'</p>'+
     (c.sources||[]).map(r=>'<blockquote><b>'+esc(r.name)+' · '+esc(r.section)+'</b><br>'+esc(r.excerpt)+'</blockquote>').join('')+'</div>').join('')
 }
 async function display(box,key,confirmed=false){
   const seq=++current
   const live=()=>seq===current&&box.isConnected
   box.innerHTML='<p role="status">Checking the saved readings and reference models…</p>'
   try{
     const params={key,same_sample:confirmed}
     const out=await api('/bench/result','POST',params)
     if(!live())return
     box.innerHTML=controls(out)
     if(box.id==='guided-review')box.scrollIntoView({block:'start'})
     const merge=box.querySelector('[data-guide="combine"]')
     if(merge)merge.onclick=()=>display(box,key,true)
     const form=box.querySelector('.guide-query'),enable=box.querySelector('.use-model')
     const options=box.querySelector('.local-options'),selector=options.querySelector('select'),info=options.querySelector('small')
     const cancel=form.querySelector('[data-cancel]')
     let running=false
     enable.onchange=async()=>{
       options.hidden=!enable.checked
       if(!enable.checked)return
       info.textContent='Checking local models…'
       try{
         const m=await api('/bench/local-models')
         selector.length=1
         for(const {name,digest,running,size} of m.models){
           selector.add(new Option(name+' · '+num(size/1e9,2)+' GB'+(running?' · running':''),JSON.stringify({name,digest})))
         }
         info.textContent=(m.version?'Ollama '+m.version+' · ':'')+m.message+' '+num(m.free_mb,0)+' MiB free · '+m.cpu_threads+' threads · up to '+m.context_tokens+' context tokens · '+m.output_tokens+' output tokens'
       }catch(err){info.textContent=err.message}
     }
     const ask=async question=>{
       if(running)return
       running=true
       const answer=box.querySelector('.guide-answer'), local=enable.checked, controller=new AbortController()
       const buttons=[...box.querySelectorAll('[data-q],.guide-query .btn-primary'),selector,enable]
       buttons.forEach(b=>b.disabled=true)
       cancel.hidden=false
       cancel.onclick=()=>controller.abort()
       const d={...params,question}
       if(local&&selector.value)d.local_model=JSON.parse(selector.value)
       answer.innerHTML='Calculating from this recording…'
       try{
         const result=await api('/bench/result','POST',d,2200,controller.signal)
         if(!live())return
         answer.innerHTML=cards(result.cards.slice(0,3))+
           (result.cards.length>3?'<details class="details"><summary>All checks and sources</summary>'+cards(result.cards.slice(3))+'</details>':'')
         if(!local)return
         answer.insertAdjacentHTML('afterbegin','<p class="model-state">Local AI is reviewing these calculations…</p>')
         const reply=await api('/bench/assistant','POST',{...d,id:result.id,consent:true},2200,controller.signal)
         if(!live())return
         answer.querySelector('.model-state').textContent=reply.event==='selection'?reply.model+' · selected findings · '+num(reply.elapsed_s,1)+' s':reply.message||'Local model unavailable. Numerical analysis remains available.'
         if(reply.cards)answer.querySelector('.model-state').insertAdjacentHTML('afterend',cards(Object.values(reply.cards)))
       }catch(err){
         answer.querySelector('.model-state')?.remove()
         answer.insertAdjacentHTML('afterbegin','<p>'+esc(controller.signal.aborted?'Cancelled. The saved recording is unchanged.':err.message)+'</p>')
       }finally{buttons.forEach(b=>b.disabled=false);cancel.hidden=true;running=false}
     }
     form.onsubmit=e=>{e.preventDefault();ask(form.querySelector('input').value.trim())}
     box.querySelectorAll('[data-guide="question"]').forEach(el=>el.onclick=()=>ask(el.dataset.q))
   }catch(err){
     if(live()){
       box.innerHTML=callout('Analysis paused',err.message,'warn')+btn('Try analysis again','retry')
       box.querySelector('button').onclick=()=>display(box,key,confirmed)
     }
   }
 }
 async function library(box){
   if(S.status.busy||S.status.can_recover){box.textContent='Finish the current recording or recover the pending data first.';return}
   try{
     const data=await sync()
     if(!box.isConnected)return
     const local=S.experiments.filter(e=>e.trial_count)
     const entries=data.sessions.filter(g=>!local.some(e=>e.id===g.session))
     const row=(label,caption,key,id)=>'<div class="easy-row"><div><strong>'+esc(label)+'</strong><small>'+esc(caption)+'</small></div><div class="controls">'+
       (key?btn('View result','report','data-key="'+esc(key)+'"'):'')+
       (id?btn('Resume','resume','data-act="resume-experiment" data-id="'+esc(id)+'"')+'<a class="btn btn-outline btn-sm" href="/api/experiments/'+encodeURIComponent(id)+'/export">Export experiment ZIP</a>':
        key&&caption.toLowerCase().endsWith('.zip')?'<a class="btn btn-outline btn-sm" href="/api/bench/experiment/'+encodeURIComponent(key)+'">Original ZIP</a>':'')+'</div></div>'
     box.innerHTML='<p>'+data.records+' recordings checked · '+data.project_models+' built-in calibration profiles · '+data.local_models+' saved models</p>'+
       (data.skipped.length?'<details><summary>'+data.skipped.length+' sources need review</summary>'+data.skipped.map(esc).join('<br>')+'</details>':'')+
       (local.slice(0,4).map(e=>row(e.label,e.trial_count+' trials · '+String(e.created).slice(0,10),data.sessions.find(s=>s.session===e.id)?.key,e.id)).join('')+
       entries.filter(e=>['unknown','standard','water'].includes(e.role)).slice(-5).reverse().map(e=>row(e.label,e.keys.length+' recordings · '+e.filename,e.key)).join('')||
       '<p>Start a test to see results here.</p>')+
       '<div class="controls"><button class="btn btn-outline btn-sm" data-page="history">All experiments and exports</button><a href="/web/bench.html">All reference data</a></div>'
     box.querySelectorAll('[data-key]').forEach(b=>b.onclick=()=>{
       const target=document.querySelector('#guided-review')
       display(target,b.dataset.key)
       target.scrollIntoView({block:'start'})
     })
   }catch(e){box.textContent='Automatic analysis paused. '+e.message+' Use Refresh files to retry.'}
 }
 function after(){
   const box=document.querySelector('#auto-library')
   if(box){
     const folder=document.querySelector('#profile-folder')
     api('/health').then(h=>{folder.textContent='This PC · '+h.data_dir}).catch(()=>{folder.textContent='Reconnect to Studio to check the active data folder.'})
     document.querySelector('[data-guide="scan"]').onclick=()=>{box.textContent='Checking files…';library(box)}
     library(box)
   }
 }
 async function trial(box){
   const {sample,trial}=box.dataset
   try{
     const synced=await sync().catch(()=>null)
     if(!box.isConnected)return
     const linked=await api('/bench/action','POST',{action:'live',eid:sample})
     if(!linked.keys.includes(trial))throw Error('This trial is not linked to the saved readings. Check its original files.')
     await display(box,trial)
     if(!synced||synced.skipped.length)box.insertAdjacentHTML('afterbegin','<p>Some local sources could not be checked. Open Overview and refresh files.</p>')
   }catch(err){
     box.innerHTML=callout('Analysis paused',err.message,'warn')+btn('Retry','retry')
     box.querySelector('button').onclick=()=>trial(box)
   }
 }
 return {on,home,form,ready,prepare,header,after,trial}
}
