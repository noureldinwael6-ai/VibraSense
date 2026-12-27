import {dampingPanel,fluidPanel,trialPanel} from './damping.js'
const $=id=>document.getElementById(id)
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const num=(v,d=4)=>Number.isFinite(v)?Number(v.toFixed(d)).toLocaleString('en-US',{maximumFractionDigits:d}):'—'
const opt=(v,t)=>'<option value="'+esc(v)+'">'+esc(t)+'</option>'
const metric=(t,v)=>'<div class="metric"><small>'+esc(t)+'</small><b>'+esc(v)+'</b></div>'
const table=(cols,rows)=>'<div class="scroll"><table><thead><tr>'+cols.map(c=>'<th>'+c+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>'
const qs=new URLSearchParams(location.search), checked=new Set()
let lib,key=qs.get('trial'),owner=qs.get('model')||sessionStorage.getItem('comparison')||'',revision=null,epoch=0,current
function message(text,bad=false){$('status').textContent=text;$('status').className=bad?'error':''}
async function guard(fn){try{await fn()}catch(e){message(e.message,true)}}
async function request(path,body,file,signal){
 const r=await fetch('/api/bench/'+path,body?{signal,method:'POST',headers:{'Content-Type':file?'application/octet-stream':'application/json'},body:file?body:JSON.stringify(body)}:{})
 if(!r.ok)throw Error((await r.json()).detail||'Request failed. Retry.')
 return r.json()
}
const act=d=>request('action',d)
function visible(){
 const q=$('find').value.toLowerCase()
 return lib.records.filter(r=>[r.role,r.fluid,r.filename,r.key].join(' ').toLowerCase().includes(q))
}
function records(){
 $('records').innerHTML=visible().map(r=>{
 const n=lib.records.filter(x=>x.session===r.session).indexOf(r)+1
 return '<label><input aria-label="Use as evidence" type="checkbox" data-mark="'+r.key+'" '+(checked.has(r.key)?'checked':'')+'><button data-key="'+r.key+'" aria-current="'+(r.key===key)+'">'+esc(r.role+' · '+(r.filename.endsWith('.csv')?r.filename.slice(0,21):'Trial '+n))+'<br>'+esc(r.key.slice(0,8)+' · '+(r.damping_label||'Review')+' · '+(r.eligible?'Candidate':r.usable?'Review':'Repeat'))+'</button></label>'
 }).join('')||'<p class="sub">No matching recordings.</p>'
}
function plot(series,xlabel,ylabel){
 const pts=series.flatMap(s=>s.xy).filter(p=>p.every(Number.isFinite))
 if(pts.length<2)return '<p>Insufficient points for a plot.</p>'
 const xx=pts.map(p=>p[0]),yy=pts.map(p=>p[1]),a=Math.min(...xx),b=Math.max(...xx),c=Math.min(...yy),d=Math.max(...yy)
 const X=x=>70+630*(x-a)/(b-a||1),Y=y=>224-192*(y-c)/(d-c||1)
 let h='<svg role="img" aria-label="'+esc(ylabel+' versus '+xlabel)+'" viewBox="0 0 730 284">'
 for(let i=0;i<=4;i++){
 const x=a+(b-a)*i/4,y=c+(d-c)*i/4
 h+='<path d="M70 '+Y(y)+'H700" stroke="#dce8e6"/><text x="64" y="'+(Y(y)+4)+'" text-anchor="end">'+num(y,2)+'</text><text x="'+X(x)+'" y="245" text-anchor="middle">'+num(x,2)+'</text>'
 }
 h+='<text x="70" y="17">'+esc(ylabel)+'</text><text x="390" y="273" text-anchor="middle">'+esc(xlabel)+'</text>'
 for(const s of series){
 const p=s.xy.filter(r=>r.every(Number.isFinite))
 h+=s.dots?p.map(r=>'<circle cx="'+X(r[0])+'" cy="'+Y(r[1])+'" r="5" fill="'+s.color+'"/>').join(''):'<polyline fill="none" stroke="'+s.color+'" stroke-width="2" points="'+p.map(r=>X(r[0])+','+Y(r[1])).join(' ')+'"/>'
 }
 return h+'</svg>'
}
function trialName(key){
 const row=lib.records.find(r=>r.key===key)
 if(!row)return esc(key.slice(0,8))
 const peers=lib.records.filter(r=>r.session===row.session)
 return peers.length>1?'Trial '+(peers.indexOf(row)+1):esc(row.role+' · '+key.slice(0,6))
}
function waterDiagnostics(b){
 if(!b.gain_cp_s)return '<p class="sub">Previous pooled comparison · this revision retains its original method.</p>'
 const training=b.training.map(r=>[trialName(r.key),num(r.temperature_c,5),num(r.water_cp,6),num(r.decay,7),num(r.gain_cp_s,6)])
 const intro='<div id="water-profile"><h3>Experimental water-only model</h3>'+
  '<div class="metrics">'+metric('Median gain',num(b.gain_cp_s,6)+' cP·s')+metric('Minimum net decay',num(b.minimum_net_s_inv,6)+' /s')+
  metric('Diagnostic gain',num(b.broader_gain_cp_s,6)+' cP·s')+'</div>'+
  '<p>Linear cP = median gain × (observed decay − air decay). Each reference gain uses its own probe temperature. Predictions use the measured decay, without looking up water at the unknown temperature.</p>'+
  table(['Training release','°C','Reference cP','Decay /s','Gain cP·s'],training)+
  '<p class="sub">'+esc(b.fit_id)+' · '+esc(b.method)+' · '+esc(b.resolution_policy)+'</p></div>'
 function scores(v){
  const shown=[v.pair,v.reverse].filter(Boolean),prior=v.prior_assumption
  const pairs=shown.length?table(['Train → test','Predicted cP','Scoring reference cP','Signed error','Constant reference error'],shown.map(f=>[
   f.train.map(trialName).join(', ')+' → '+trialName(f.test),num(f.linear_cp,5),num(f.reference_cp,5),num(f.signed_error_pct,3)+'%',num(f.constant_error_pct,3)+'%'])):''
  const rows=v.folds.map(f=>[trialName(f.test),num(f.linear_cp,5),num(f.reference_cp,5),num(f.signed_error_pct,3)+'%',num(f.boundary_equal_density_cp,5),num(f.constant_cp,5),esc(f.flags.join(' · '))])
  const transfer=prior?'<p class="note warn">Earlier session · '+num(v.transfer_mape_pct,3)+'% mean absolute error, conditional on a stale '+num(prior.assumed_c,5)+' °C probe reading, '+num(prior.measured_age_s,1)+' s old. Release marker '+num(prior.release_s,3)+' s. This session never sets the saved gain.</p>':''
  const windows=Object.entries(v.window_mape_pct).sort((a,b)=>parseInt(a[0])-parseInt(b[0]))
  return '<section class="checks"><h3>Historical water repeatability · '+esc(v.session.slice(0,8))+'</h3>'+pairs+
   '<p>Each diagnostic prediction trains on the other releases only. This set includes flagged traces for comparison. Original exclusions remain in force.</p>'+
   '<div class="metrics">'+metric('Linear MAPE',num(v.linear_mape_pct,3)+'%')+metric('Worst absolute error',num(v.max_ape_pct,3)+'%')+
   metric('Equal-density boundary',num(v.boundary_mape_pct,3)+'%')+metric('Constant water',num(v.constant_mape_pct,3)+'%')+'</div>'+
   '<p>MAPE is the mean absolute percentage error against a temperature-based water reference. The constant baseline uses the median training reference and ignores the trace. These checks cannot establish viscosity accuracy.</p>'+
   (rows.length?table(['Held out','Linear cP','Reference cP','Error','Boundary cP','Constant cP','Flags'],rows):'<p>No complete set of water checks.</p>')+
   '<details><summary>Fitting interval sensitivity</summary><p>Each interval is refitted separately. Only 5–17 s is used in the selected profile.</p>'+
   table(['Time after release','Water MAPE'],windows.map(([k,v])=>[esc(k),num(v,3)+'%']))+'</details>'+transfer+'</section>'
 }
 return intro+b.checks.map(scores).join('')
}
function waterResult(out){
 const p=out.prediction,profile=out.experimental_profile
 if(!profile)return ''
 const notes=p.linear_cP!=null?'<div class="metrics">'+metric('Gain used',num(p.gain_cp_s,6)+' cP·s')+metric('Air decay',num(p.air_decay_per_s,7)+' /s')+
  metric('Minimum net decay',num(p.minimum_net_s_inv,6)+' /s')+
  (p.scoring_reference_cP!=null?metric('Scoring reference',num(p.scoring_reference_cP,5)+' cP')+metric('Signed difference',num(p.error_cP,5)+' cP'):'')+'</div>':''
 return '<div class="note warn"><b>Experimental water-only model</b> · '+esc(profile.method)+
  (p.training_ids?'<p>Held out from training. Fitted using '+p.training_ids.map(trialName).join(', ')+'.</p>':'')+notes+
  '<small>Calibration '+esc(out.calibration.slice(0,12))+' · '+esc(profile.fit_id)+'</small></div>'
}
function modelDetails(){
 const q=$('query').value.toLowerCase(),filter=$('filter').value
 const opts=lib.models.filter(m=>(filter==='all'||!!m.archived===(filter==='archived'))&&[m.name,...m.tags].join(' ').toLowerCase().includes(q))
 opts.sort((a,b)=>$('sort').value==='name'?a.name.localeCompare(b.name):$('sort').value==='created'?b.created.localeCompare(a.created):(a.body.water.sd??Infinity)-(b.body.water.sd??Infinity))
 $('models').innerHTML=table(['Calibration','Setup','Water n','D /s','SD /s','Revision',''],opts.map(m=>[
  esc(m.name),m.body.setup.slice(0,9),m.body.water.n,num(m.body.water.decay,6),num(m.body.water.sd,6),m.active.slice(0,9),
  m.archived?'<button data-restore="'+m.id+'">Restore</button>':'<button data-choose="'+m.id+'">Select</button>']))
 const m=lib.models.find(m=>m.id===owner)
 $('manageDetails').innerHTML=''
 if(!m)return
 const b=m.body,a=b.air,w=b.water,rel=b.relation
 const ratio=x=>(x-a.decay)/(w.decay-a.decay)
 const baseline=x=>b.gain_cp_s?b.gain_cp_s*(x-a.decay):w.cp*ratio(x)
 const boundary=x=>{
  if(!b.training)return w.cp*ratio(x)**2
  const values=b.training.map(r=>r.water_cp*((x-a.decay)/(r.decay-a.decay))**2).sort((p,q)=>p-q)
  return (values[Math.floor(values.length/2)]+values[Math.floor((values.length-1)/2)])/2
 }
 const series=Array.from({length:80},(_,i)=>a.decay+(w.decay-a.decay)*(i+1)/48)
 $('manageDetails').innerHTML='<h3>'+esc(m.name)+'</h3><div class="line"><label>Immutable revisions<select id="version">'+m.versions.map(v=>opt(v.id,v.created+' · '+v.id.slice(0,8))).join('')+'</select></label><button id="rollback">Use revision</button><button id="archive">Archive</button><a class="btn" href="/api/bench/model/'+m.id+'">Export private calibration</a></div>'+
 '<div class="metrics">'+metric('Air background',num(a.decay,6)+' /s')+metric('Pooled water',num(w.decay,6)+' /s')+metric('Water at '+num(w.temperature_c,5)+' °C',num(w.cp,6)+' cP')+metric('Diagnostic median · '+b.broad.n,num(b.broad.decay,6)+' /s')+'</div>'+
 '<p class="note warn">'+esc(b.warning+' '+(b.frequency_warning||''))+'</p>'+
 plot([{xy:series.map(x=>[x,baseline(x)]),color:'#087d76'},{xy:series.map(x=>[x,boundary(x)]),color:'#c27623'},{xy:b.points.map(p=>[p.decay,p.cp]),dots:true,color:'#8396b2'},{xy:rel.decay.map((x,i)=>[x,rel.cp[i]]),dots:true,color:'#172b4d'}],'Net comparison by measured magnetic decay (1/s)','Dynamic viscosity (cP)')+
 '<p>Teal · linear. Amber · boundary layer assuming equal frequency and density. Light dots · individual releases. Dark dots · pooled standards. Outside the standards these are assumptions only.</p>'+
 '<p>'+esc(rel.reason)+' · '+esc(b.assumption)+' <a href="'+b.source+'" target="_blank" rel="noreferrer">IAPWS</a></p>'+
 table(['Input','Role','Use','Decay /s','Flags'],b.points.map(p=>[p.key.slice(0,8),esc(p.role),esc(p.use),num(p.decay,6),esc(p.flags.join(', '))]))+
 waterDiagnostics(b)+'<h3>Individual comparison eligibility</h3>'+table(['Trial','Scope','Linear cP','Reference','Error cP','Limit'],b.holdouts.map(h=>[h.key.slice(0,8),esc(h.kind),num(h.prediction.linear_cP,5),num(h.reference_cP,5),num(h.error_cP,5),esc(h.prediction.reason||'')]))+
 '<details><summary>Standards, residuals and validation by liquid or session</summary><pre>'+esc(JSON.stringify(rel,null,2))+'</pre></details>'
 $('version').value=m.active
}
async function refresh(selected,choice){
 const rig=$('rig').value
 lib=await request('library')
 $('rig').innerHTML=lib.apparatus.map(r=>opt(r.id,r.name)).join('')
 $('rig').value=rig||'measured-60g'
 $('experiment').innerHTML=lib.experiments.map(r=>opt(r.id,r.label+' · '+r.id.slice(0,8))).join('')
 $('model').innerHTML=opt('','Automatic matching')+lib.models.filter(m=>!m.archived).map(m=>opt(m.id,m.name)).join('')
 owner=choice??owner
 $('model').value=owner
 owner=$('model').value
 sessionStorage.setItem('comparison',owner)
 modelDetails()
 key=selected||key||lib.records.at(-1)?.key
 if(key&&lib.records.some(r=>r.key===key))await choose(key)
 else records()
}
async function choose(k){
 key=k;revision=null;$('sameSample').checked=false
 const row=lib.records.find(r=>r.key===key)
 const link=lib.links?.[row?.session]
 if(link&&!qs.has('model')){
   const linked=lib.models.find(m=>m.id===link.owner&&!m.archived)
   owner=linked&&linked.active===link.revision&&link.setup===row.setup?link.owner:''
   $('model').value=owner;modelDetails()
   if(!owner)message('The linked setup or revision changed. Review and reselect the calibration.',true)
 }
 $('rho').value=row?.density??''
 records()
 await evaluate()
}
function params(){
 return {key,revision,same_sample:$('sameSample').checked,owner:owner||null,density:$('rho').value?Number($('rho').value):null}
}
const actions=['What should I do next?','Which fluids are similar?','Compare standards','Explain damping','Analyze experiment','Explain this result','Why did this trial fail?','Compare with water','Estimate unknown fluid']
function cards(list){
 return list.map(c=>'<div class="note"><b>'+esc(c.title)+'</b><p>'+esc(c.text)+'</p>'+c.facts.map(f=>esc(f.label+' · '+f.value+' '+f.unit)).join('<br>')+'</div>').join('')
}
function recovery(out){
 const v=out.v3,r=out.trial
 if(!v)return ''
 const badge=v.classification==='recoverable'?'Recovered for review':v.classification==='diagnostic'?'Diagnostic only':'Review required'
 const summary='<div class="line"><h3 class="grow">V3 · '+badge+'</h3><strong>'+esc(v.original_decision||'Recorded')+' originally</strong></div>'
 const metrics='<div class="metrics">'+metric('Accepted windows',(v.accepted||0)+' / 5')+
 metric('Net decay',num(v.net_decay_per_s,6)+' /s')+metric('Adaptive decay',num(v.adaptive?.beta,6)+' /s')+
 (v.water_equivalent_cP!=null?metric('Water equivalent',num(v.water_equivalent_cP,5)+' cP')+metric('Scoring reference',num(v.scoring_reference_cP,5)+' cP'):'')+'</div>'
 const windows=(v.windows||[]).map(w=>[num(w.offset)+'–'+num(w.offset+12),num(w.decay,6),num(w.hz,5),num(w.r2,3),esc(w.accepted?'Used':w.reason||'Needs air')])
 const chart=(v.windows||[]).map(w=>'<div class="v3bar"><span>+'+num(w.offset)+' s</span><meter aria-label="XYZ fit quality" min="0" max="1" value="'+num(Math.max(0,w.r2||0),5)+'"></meter><span>'+esc(w.accepted?'Used':w.reason||'Needs air')+'</span></div>').join('')
 const repeat=v.repeated
 const more=(v.sensitivity_cP?'<p>Window sensitivity '+v.sensitivity_cP.map(q=>num(q,5)).join(' – ')+' cP · Combined noise and gain sensitivity '+num(v.combined_response_cP,5)+' cP.</p>':'')+
 (repeat?'<p><b>Same experiment</b> · '+repeat.used+' of '+repeat.total+' net decays · mean '+num(repeat.mean_net_per_s,5)+' /s'+(repeat.used>1?' · SD '+num(repeat.sd_per_s,5)+' /s · SEM '+num(repeat.independent_sem_per_s,5)+' /s. Expected independent scatter reduction '+num(repeat.random_component_reduction_pct,1)+'%. Shared bias remains.':'')+'</p>':'')
 const checks=v.checks?.length?'<details><summary>Water recovery · '+v.checks.length+' held out · '+num(v.mape_pct,3)+'% mean absolute error</summary><p>Retrospective same-water comparison. Each target was excluded from its own calibration. The prior session assumes stale temperature where indicated.</p>'+
 table(['Target','V3 cP','Reference cP','Error','Prior only cP','Assumed °C'],v.checks.map(h=>[trialName(h.key),num(h.water_equivalent_cP,5),num(h.scoring_reference_cP,5),num(h.error_pct,3)+'%',num(h.conditional_prior_cP,5),num(h.prior_assumed_c,3)]))+'</details>':''
 const link=lib.links?.[r.session]
 const associate=r.role==='unknown'&&v.reference_count?'<button id="associate">'+(link?.revision===out.calibration?'Reference linked · refresh':'Link this water reference to this experiment')+'</button>':''
 return '<div id="recovery" class="note">'+summary+metrics+'<p><b>'+esc(v.status.replaceAll('_',' '))+'</b> · '+esc(v.action)+'</p>'+more+
 '<p class="sub">'+esc((v.compatibility||[]).join(' '))+' V3 does not report physical viscosity.</p>'+associate+
 (windows.length?'<details><summary>Inspect five XYZ windows · fit quality</summary><p>Observed release '+num(v.release_s,5)+' s · Air '+num(v.air_decay,7)+' /s · Window span '+num(v.span_per_s,6)+' /s</p>'+chart+
 table(['After release (s)','Decay /s','Mode Hz','R²','Use'],windows)+'<p>'+esc(v.warning)+' '+esc(v.reference_source)+'</p></details>':'')+checks+'</div>'
}

let virtualEpoch=0
function resetVirtual(){
 virtualEpoch++
 $('control').innerHTML=opt('','Choose matching water')+opt($('group').value,'Setup '+$('group').value+' · four controls')
 $('virtualResult').replaceChildren()
}
$('group').addEventListener('input',resetVirtual)
$('control').addEventListener('change',()=>{virtualEpoch++;$('virtualResult').replaceChildren()})
resetVirtual()
async function virtualReplay(){
 const turn=++virtualEpoch,group=Number($('group').value),control=Number($('control').value)
 if(!Number.isInteger(group)||group<1||group>3564||control!==group)throw Error('Select one of the 3,564 virtual groups and its same-setup control.')
 const pane=$('virtualResult')
 pane.textContent='Checking the releases and simulating matched responses…'
 const x=await request('virtual',{group,control}).catch(e=>{pane.textContent='';throw e})
 if(turn!==virtualEpoch)return
 const describe=m=>m.virtual_cP==null?'Withheld':num(m.virtual_cP,4)+' cP'
 const comparison=(title,m)=>[title,describe(m),m.bounds_cP.map(v=>num(v,4)).join(' – '),num(m.distance,3)]
 const rows=x.v2.map((v,i)=>[i+1,num(v),num(x.v3[i]),num(x.risk[i]),num(x.disagreement[i],2),num(x.lower[i])+' – '+num(x.upper[i])])
 pane.innerHTML='<h3>Simulation only · '+esc(x.design)+' group '+group+'</h3><div class="metrics">'+
 metric('Sample traces',x.samples+' / 8')+metric('Water controls',x.controls+' / 4')+
 metric('V3 singles withheld',x.withheld+' / 8')+metric('Matched virtual estimate',describe(x.matched))+'</div>'+
 '<p>'+esc(x.explanation)+'</p>'+table(['Simulation','Estimate','5–95% spread (cP)','Distance'],[comparison('Repeated sample',x.repeats),comparison('With water',x.matched)])+
 (x.log_width_reduction_pct!=null?'<p>Log range reduction vs repeats '+num(x.log_width_reduction_pct,1)+'%.</p>':'')+
 '<h3>Single-release risk comparison</h3>'+table(['Release','V2 cP','V3 cP','Log error scale','Model ratio','V3 range (cP)'],rows)+
 '<p class="sub">Dashes indicate withheld or unresolved estimates. A ratio near 1 means the forest and neighboring simulations agree. The ranges describe virtual variation, with no guaranteed physical coverage.</p>'
 const link=document.createElement('a')
 link.download='simulation-group-'+group+'.json'
 link.href='data:application/json;charset=utf-8,'+encodeURIComponent(JSON.stringify(x,null,2))
 link.className='btn';link.textContent='Save virtual report';pane.append(link)
}

function unified(u){
 if(!u)return ''
 const units=(x,unit)=>Number.isFinite(x)?num(x,4)+' '+unit:'—'
 const r=u.records[0]||{}, b=u.batch||{}, m=r.models||{}
 const bounds=u.range_cP?.map(v=>num(v,4)).join(' – ')
 const row=(t,v)=>metric(t,units(v,'cP'))
 return '<section id="unified"><h2>'+esc(u.reliability)+'</h2><div class="metrics">'+
 metric('Dynamic viscosity',units(u.dynamic_cP,'cP'))+metric('Kinematic viscosity',units(u.kinematic_cSt,'cSt'))+
 metric(u.validated?'Indicative range':'Simulation range',bounds?bounds+' cP':'—')+
 metric('Viscosity inputs',u.usable+' / '+u.attempts)+metric('Resolved responses',u.motion_usable+' / '+u.attempts)+metric('Temperature',units(u.temperature_C,'°C'))+
 metric('Density',units(u.density_kg_m3,'kg/m³'))+'</div>'+
 '<p class="sub">'+esc(b.median_cP?'Same specimen · median of compatible releases':u.validated?'Approved calibration':'Selected release · '+u.status.replaceAll('_',' '))+
 (u.validated?'':' · Simulation ranges have no guaranteed physical coverage.')+'</p>'+
 (u.warnings.length?'<div class="note warn">'+u.warnings.map(esc).join('<br>')+'</div>':'')+
 '<p class="note"><b>Next step</b> · '+esc(u.action)+'</p>'+trialPanel(u)+fluidPanel(u)+
 '<details><summary>Advanced Analysis · model decisions and repeats</summary>'+
 '<p>'+esc((u.route||'Withheld')+' · '+(m.decision_basis||u.status))+'</p>'+
 (b.median_cP?'<div class="metrics">'+row('Median · same setup',b.median_cP)+row('Joint model',b.joint_cP)+metric('Median deviation',num(b.mad_fraction*100,2)+'%')+'</div><p>Shared errors persist across releases. The median performed better in the shared-setup holdouts. The joint model is a cross-check.</p>':'')+
 '<div class="metrics">'+row('V2 screened',m.v2)+row('V3 candidate',m.v3_candidate)+row('V4 drag',m.drag_physics_cP)+row('V5 core',m.core)+row('Library',m.library)+'</div>'+
 '<p>These calculations share a waveform. Only one route is selected. Drag sensitivity uses alternative loss laws, added mass, radius and spring assumptions.</p>'+
 table(['Recording','Status','Route','cP','°C'],u.records.map(v=>[esc(v.key.slice(0,8)),esc(v.status),esc(v.route||'—'),num(v.diagnostic_cP),num(v.temperature_C)]))+
 '<details><summary>Numerical evidence, assumptions and provenance</summary><pre>'+esc(JSON.stringify(u,null,2))+'</pre></details></details></section>'
}

async function evaluate(){
 cancelAI()
 if(!key)return
 const n=++epoch
 $('results').setAttribute('aria-busy','true')
 const out=await request('result',params()).finally(()=>{if(n===epoch)$('results').removeAttribute('aria-busy')})
 if(n!==epoch)return
 current=out;delete $('results').dataset.stale
 const r=out.trial,f=r.fit||{},p=out.prediction,m=r.metrics,g=out.counts
 const lines=r.trace?plot([{xy:r.trace,color:'#087d76'},{xy:f.overlay,color:'#d87921'}],'Device time (s)','Dominant axis (counts)'):''
 $('results').innerHTML=unified(out.unified)+'<section><h2>'+esc(r.role+' · '+r.key.slice(0,8))+'</h2>'+
 '<p class="sub">Session · '+g.saved+' saved · '+g.usable+' usable · '+g.candidates+' candidates · '+g.originally_accepted+' originally accepted</p>'+
 '<div class="metrics">'+metric('Release',num(r.release_s,3)+' s')+metric('Magnetic decay',num(f.decay,6)+' /s')+metric('Mode',num(f.hz,4)+' Hz')+metric('Temperature',num(r.temperature_c,5)+' °C')+'</div>'+
 '<p>'+esc(r.temperature_origin)+' · '+esc(r.reason)+' '+esc(r.flags.join(' · '))+'</p>'+
 '<details><summary>Advanced Analysis · calibration and motion recovery</summary>'+
 (p.linear_cP!=null?'<h2>'+esc(p.scope||'Provisional estimate')+'</h2><div class="metrics">'+metric('Linear',num(p.linear_cP,5)+' cP')+metric('Boundary layer',num(p.boundary_cP,5)+' cP')+metric('Linear kinematic',num(p.linear_cSt,5)+' cSt')+metric('Model spread',num(p.model_spread_cP,5)+' cP')+'</div>':'<p class="note warn"><b>'+ (r.usable?'Estimate withheld':'Repeat needed')+'</b> · '+esc(p.reason)+'</p>')+
 recovery(out)+waterResult(out)+'<p class="note">'+esc(out.tip)+'</p>'+lines+(lines?'<p class="sub">Recorded projection in teal · fitted decay in amber. '+esc(f.fit_id||r.version)+' · Window '+f.relative_s.map(x=>num(x,2)).join(' to ')+' seconds after release.</p>':'')+
 '<p>'+esc(out.limitations)+'</p><p class="sub">Linear assumes damping above air is proportional to viscosity. The alternative assumes boundary-layer damping and uses measured density and frequency.</p>'+
 '</details><div class="line"><a class="btn" href="/api/bench/export/'+out.id+'">Save JSON</a><a class="btn" href="/api/bench/export/'+out.id+'?kind=csv">Save CSV</a><span class="sub">Saved locally · '+out.id.slice(0,9)+'</span></div></section>'+
 '<section><h2>Analysis assistant</h2><p>Numerical tools work offline. The optional local model can highlight findings from this result. All values come from the numerical tools.</p><label><input type="checkbox" id="optin"> Use local AI on this result</label><details><summary>Local model options</summary><p>Default uses the packaged Qwen on Windows. Check this PC to select an already installed local Ollama model. No downloads.</p><div class="line"><button id="inventory">Check this PC</button><select id="local-model" aria-label="Local model"><option value="">Default Qwen</option></select></div><p id="model-info" class="sub" role="status"></p></details><button id="stop-ai" hidden>Cancel local AI</button><p id="provider" class="sub">'+esc(lib.provider.state+' · '+lib.provider.tip)+'</p><div class="line">'+actions.map(q=>'<button data-question="'+q+'">'+q+'</button>').join('')+'</div><div id="answer" role="status"></div></section>'+
 '<details><summary>Hold, fit, temperature and original decision</summary><p>'+esc(r.original.reason||'No prior decision')+'</p><div class="metrics">'+metric('Fresh samples',m.fresh+' / '+m.rows)+metric('Gap',num(m.longest_gap_ms)+' ms')+metric('Residual RMS',num(f.residual_counts,2)+' counts')+metric('Envelope',num(f.peak_decay,6)+' /s')+metric('Entered reference',num(r.reference_cp,6)+' cP')+metric('Water correction',num(r.corrected_cp,6)+' cP')+'</div><pre>'+esc(JSON.stringify({hold:r.hold,metrics:m,model:p,windows:[f,...(r.sensitivity||[])].map(({overlay,...v})=>v),age_s:r.temperature_age_s,hash:r.raw_sha256,processing_ms:r.processing_ms},null,2))+'</pre></details>'+
 '<details'+(r.trace_only&&r.marker==null?' open':'')+'><summary>Review interval or annotate a manual marker</summary><p>Suggested release '+num(r.suggested_s)+' s. Blank fields use the automatic policy. Manual windows stay diagnostic. The original decision is preserved.</p><div class="line"><label>Release (s)<input id="mark" type="number" step="any"></label><label>Start after release<input id="start" type="number" step="any"></label><label>End after release<input id="end" type="number" step="any"></label><label>Manual °C<input id="temp" type="number" step="any"></label><label>Source role<select id="newrole">'+$('role').innerHTML+'</select></label><button id="revise">Save review</button></div><label>View saved revision<select id="versions">'+out.revisions.map(v=>opt(v.id,v.created+' · '+v.id.slice(0,9))).join('')+'</select></label></details>'+
 '<details><summary>Compare releases in this session</summary>'+table(['Trial','Decay /s','Mode Hz','Decision'],out.comparison.map(q=>[q.id.slice(0,8),num(q.decay,6),num(q.hz,5),esc(q.reason)]))+'</details>'
 if(out.unified?.damping)$('unified').after(dampingPanel(out.unified.damping))
 $('newrole').value=r.role;$('versions').value=r.revision
 $('mark').value=r.marker??'';$('temp').value=r.manual??''
 $('start').value=r.interval?.[0]??'';$('end').value=r.interval?.[1]??''
}
let inference=null
function cancelAI(){
 if(!inference)return
 inference.abort()
 inference=null
 if($('stop-ai'))$('stop-ai').hidden=true
 if($('provider'))$('provider').textContent='Local analysis stopped. Numerical findings remain available.'
}
async function inventory(){
 const select=$('local-model'),info=$('model-info')
 info.textContent='Checking local Ollama…'
 const status=await request('local-models')
 select.innerHTML=opt('','Default Qwen')+status.models.map(m=>opt(JSON.stringify({name:m.name,digest:m.digest}),m.name+' · '+num(m.size/1048576,0)+' MiB'+(m.running?' · loaded':'')+' · '+m.digest.slice(0,12))).join('')
 info.textContent=[status.message,status.version?'Ollama '+status.version:'',num(status.free_mb,0)+' MiB free',status.cpus+' logical processors',
   ...status.models.filter(m=>m.running&&Number.isFinite(m.vram_bytes)).map(m=>m.name+' · '+num(m.vram_bytes/1048576,0)+' MiB VRAM in use')].filter(Boolean).join(' · ')
}
async function ask(question){
 cancelAI()
 if($('results').dataset.stale)throw Error('Apply density or save the revised inputs first.')
 const id=++epoch,answer=$('answer'),local=$('optin').checked
 const body={...params(),question}
 const out=await request('result',body)
 if(epoch!==id)return
 answer.innerHTML=cards(out.cards.filter(c=>!c.title.startsWith('V3 ·')))+'<details><summary>Advanced motion analysis</summary>'+cards(out.cards.filter(c=>c.title.startsWith('V3 ·')))+'</details>'
 if(!local)return
 $('provider').textContent='Loading the local model… Numerical findings are ready below.'
 const controller=inference=new AbortController()
 $('stop-ai').hidden=false
 let response
 try{
   const model=$('local-model').value
   response=await request('assistant',{...body,id:out.id,consent:true,local_model:model?JSON.parse(model):null},null,controller.signal)
 }catch(error){
   if(!controller.signal.aborted&&id===epoch)$('provider').textContent='Numerical findings are ready. '+error.message
   return
 }finally{
   if(inference===controller){inference=null;if($('stop-ai'))$('stop-ai').hidden=true}
 }
 if(epoch!==id||response.id!==out.id)return
 $('provider').textContent=response.event==='selection'?'Ready · '+response.model+' selected verified tools · '+response.tokens+' tokens · '+num(response.elapsed_s,2)+' s':'Numerical report · '+response.message
 if(response.cards)answer.innerHTML='<h3>Local AI highlights</h3>'+cards(Object.values(response.cards))+'<h3>Numerical tools</h3>'+answer.innerHTML
}
async function chooseModel(id){
 owner=id;$('model').value=id;sessionStorage.setItem('comparison',id)
 modelDetails()
 await evaluate()
}
document.addEventListener('click',e=>{
 const b=e.target.closest('button')
 if(!b)return
 guard(async()=>{
 b.disabled=true;message('')
 try{
 const id=b.id,d=b.dataset
 if(d.key)return await choose(d.key)
 if(id==='projectCheck'){
   const info=await act({action:'project_list'})
   const files=info.files
   $('projectLabel').hidden=$('projectOpen').hidden=!files.length
   $('projectFiles').innerHTML=files.map(x=>opt(x.id,x.name)).join('')
   $('projectInfo').textContent=info.profiles+' project profiles · '+info.controls+' shared recordings · '+info.historical+
     ' historical calibration datasets · '+Object.values(info.properties).reduce((a,b)=>a+b,0)+' property entries. '+
     (files.length?files.length+' unique files available. Only compatible evidence is compared.':'No project folder found. Import an experiment ZIP above.')
   return
 }
 if(id==='projectOpen'){
   const r=await act({action:'project_review',id:$('projectFiles').value})
   await refresh(r.preferred,'')
   message('Opened the best available release. All attempts are retained.')
   return
 }
 if(id==='inventory')return await inventory()
 if(id==='stop-ai')return cancelAI()
 if(d.question)return await ask(d.question)
 if(d.choose)return await chooseModel(d.choose)
 if(id==='simulate')return await virtualReplay()
 if(id==='associate'){
   if($('results').dataset.stale||!current)throw Error('Apply inputs before linking.')
   await act({...params(),action:'associate',id:current.id})
   await refresh(key,owner);message('Linked for research. Calibration changes require review.');return
 }
 if(id==='newTest'){
   localStorage.setItem('vs_m3_setup',$('rig').value)
   location.href='/#test';return
 }
 if(id==='manage'){$('library').hidden=!$('library').hidden;return}
 if(id==='apply')return await evaluate()
 if(id==='add'){
   const f=$('file').files[0]
   if(!f)throw Error('Choose a file first.')
   if(f.size>24*1024**2)throw Error('Choose a file under 24 MiB.')
   message('Checking original files and fitting each release…')
   const r=await request('import?'+new URLSearchParams({name:f.name,role:$('role').value,apparatus:$('rig').value}),f,true)
   await refresh(r.preferred||r.keys?.[0],r.owner)
   if(r.owner){
     $('library').hidden=false
     const selected=lib.models.find(m=>m.id===r.owner)
     await choose(selected?.body.checks?.[0]?.pair?.test||selected?.body.water.ids[0]||key)
   }
   message('Imported locally. Original files and prior decisions preserved.')
   return
 }
 if(id==='open'){
   message('Checking saved trials…')
   const r=await act({action:'live',eid:$('experiment').value,water:$('knownWater').checked})
   if(!r.keys.length)throw Error('No physical release in that experiment.')
   await refresh(r.preferred||r.keys.at(-1));message('Motion saved · analysis ready.');return
 }
 if(id==='revise'){
   const read=k=>$(k).value?Number($(k).value):null
   const a=read('start'),b=read('end')
   if((a===null)!==(b===null))throw Error('Enter both ends of the interval.')
   const receipt=await act({action:'review',key,role:$('newrole').value,marker:read('mark'),manual:read('temp'),interval:a==null?null:[a,b]})
   const density=$('rho').value
   await refresh(key)
   if(density&&density!==$('rho').value){$('rho').value=density;await evaluate()}
   message(receipt.refit_warning||'Review saved. Compatible selected references refitted. Earlier revisions remain available.',!!receipt.refit_warning);return
 }
 if(d.restore||['create','clone','revision','rename','archive','rollback'].includes(id)){
   const selection=[...checked]
   if(id==='revision'&&!selection.length){
    const selected=lib.models.find(m=>m.id===owner)
    if(!selected)throw Error('Select a calibration first.')
    selection.push(...selected.body.points.map(p=>p.key))
   }
   const r=await act({action:d.restore?'restore':id,owner:d.restore||owner,name:$('name').value,keys:selection,value:id==='rollback'?$('version').value:$('name').value})
   await refresh(key,r.owner)
   message('Calibration library saved.');return
 }
 }finally{b.disabled=false}
 })
})
document.addEventListener('change',e=>guard(async()=>{
 const el=e.target
 if(el.dataset.mark)el.checked?checked.add(el.dataset.mark):checked.delete(el.dataset.mark)
 if(el.id==='all'){for(const r of visible())el.checked?checked.add(r.key):checked.delete(r.key);records()}
 if(el.id==='model')await chooseModel(el.value)
 if(el.id==='versions'){revision=el.value;await evaluate()}
 if(['sort','filter'].includes(el.id))modelDetails()
 if(el.id==='local-model')cancelAI()
 if(el.id==='optin'&&!el.checked){cancelAI();epoch++;$('answer').textContent='';$('provider').textContent=lib.provider.state}
}))
document.addEventListener('input',e=>guard(async()=>{
 const id=e.target.id
 if(['sameSample','rho','temp','start','end','mark','newrole'].includes(id)){
   cancelAI();$('results').dataset.stale='1';epoch++;if($('answer'))$('answer').textContent=''
   if($('provider'))$('provider').textContent='Inputs changed. Apply or save the review before requesting analysis.'
   if(id==='sameSample')message('Apply to update the repeat analysis.')
   if(id==='rho')message('Apply the density to refresh the saved result.')
 }
 if(id==='query')modelDetails()
 if(id==='find')records()
 if(id==='name'){
  const v=e.target.value.trim()
  if(!v){$('hint').textContent='Enter a unique name.';return}
  const r=await request('name?value='+encodeURIComponent(v))
  if($('name').value.trim()===v)$('hint').textContent=r.suggestion===v?'Name available.':'Suggested name · '+r.suggestion
 }
}))
// Do not collapse an import the operator has already started while loading a replay.
let importTouched=false
for(const type of ['pointerdown','keydown','focusin','change','input']){
 $('import').addEventListener(type,()=>{importTouched=true},{once:true})
}
guard(async()=>{
 if(qs.get('eid')){
   const r=await act({action:'live',eid:qs.get('eid')})
   key=key||r.preferred||r.keys.at(-1)
 }
 await refresh()
 if(key&&!importTouched)$('import').open=false
 if(qs.has('library'))$('library').hidden=false
})
