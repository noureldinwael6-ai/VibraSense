// Exhibition mode uses the existing acquisition wizard and immutable server-side decisions.
import {directResult,trialDetails} from './lab.js'
export function createExhibition({S,api,esc,navigate,render,refreshData,toast}){
 let session='',screen='start',report=null,busy=false,abort=null,lib=null,scenario={}
 const h=v=>esc(String(v??''))
 const show=(v,u='')=>Number.isFinite(v)?Number(v.toPrecision(5))+' '+u:'Unavailable'
 const btn=(text,cmd,main=false,attrs='')=>'<button type="button" class="'+(main?'btn btn-primary':'expo-link')+'" data-ex="'+cmd+'" '+attrs+'>'+h(text)+'</button>'
 const input=(label,key,type='text',value='',attrs='required')=>'<label>'+h(label)+'<input name="'+key+'" type="'+type+'" value="'+h(value)+'" '+(type==='number'?'step="any" ':'')+attrs+'></label>'
 const pick=(label,key,arr,value)=>'<label>'+h(label)+'<select name="'+key+'">'+arr.map(v=>'<option '+(String(v)===String(value)?'selected':'')+'>'+h(v)+'</option>').join('')+'</select></label>'
 const tick=(title,key,required=false)=>'<label class="tick"><input name="'+key+'" type="checkbox" '+(required?'required':'')+'>'+h(title)+'</label>'
 const line=(title,value)=>'<div class="line"><span>'+h(title)+'</span><strong>'+h(value)+'</strong></div>'
 const fold=(title,body)=>'<details><summary>'+h(title)+'</summary>'+body+'</details>'
 const card=(title,body)=>'<section class="card"><h2>'+h(title)+'</h2>'+body+'</section>'
 const json=x=>'<pre>'+h(JSON.stringify(x,null,2))+'</pre>'
 const row=x=>'<div class="row">'+x+'</div>'
 const grid=x=>'<div class="expo-grid">'+x+'</div>'
 const submit=text=>'<button type="submit" class="btn btn-primary">'+h(text)+'</button>'
 const form=(name,body)=>'<form data-exform="'+name+'">'+body+'</form>'
 const go=async s=>{screen=s;report=null;if(S.page!=='exhibition')navigate('exhibition');else{await render();window.scrollTo(0,0)}}
 const endpoint='/exhibition/'
 const download=eid=>'<a class="btn btn-outline" href="/api/experiments/'+encodeURIComponent(eid)+'/export">Export experiment ZIP</a>'
 const headers=()=>screen==='session'&&report?.experiment?.metadata?.studio?
   '<div class="expo-top"><div><div class="label">'+title()+' · direct damping</div><h1>'+h(report.experiment.label)+'</h1></div><button class="btn btn-outline" data-page="records">Analysis &amp; library</button></div>':'<div class="expo-top"><div><div class="label">Laboratory Studio / Exhibition</div><h1>'+h(({start:'Choose your experiment',known:'Check known sample',unknown:'Test unknown',session:'Release review',simulate:'Virtual laboratory',replay:'Recorded experiments'})[screen])+'</h1></div>'+
   (screen==='start'?'':btn('← Exhibition home','start'))+'</div>'
 function home(){
  return card('Start a measurement','<p>Use a separate bottle or batch for a blind check. All attempts are saved on this computer.</p>'+
   row(btn('Check known sample','known',true)+btn('Test unknown','unknown')+'<button class="expo-link" data-act="open-connect">Manage device</button>')+
   '<p class="hint">Start at rest → pull down 30 mm → release freely → review each attempt. Three confirmed releases are recommended.</p>')+
   grid(card('Review recorded motion','<p>Explore saved water and oil runs without a sensor. Historical results stay separate.</p>'+btn('Open replay','replay'))+
        card('Explore the physics','<p>Compare models, inject sensor faults or study virtual standards.</p>'+btn('Run simulation','simulate')))+
   card('Saved sessions',lib.sessions.map(e=>'<div class="line"><span><b>'+h(e.label)+'</b> · '+h(e.created.slice(0,10))+' · '+e.trial_count+' attempts</span>'+btn('Resume or review','session',false,'data-id="'+h(e.id)+'"')+'</div>').join('')||'<p>No exhibition sessions yet. Earlier work is under Experiments & exports.</p>')+
   card('Before the demonstration','<p>Check wiring, LCD, temperature settling, submerged travel, clearance, bottom mount and a same-setup dry run. Save a setup photo and bottle identity. Keep the control and blind releases independent.</p>'+
   fold('Limits of this rig','<p>Recorded dry frequency 1.3856 Hz. The static 9.05538 N/m and 0.06333 kg estimate gives 1.903 Hz. Check operating stiffness and mass. The original 7 N/m setup remains separate. Confirm SAE 50 opacity and test glycerin if required. Speed needs an independently validated position scale.</p>'))
 }
 function setup(){
  const known=screen==='known'
  return card('1 · Identify the setup and sample','<p>'+(known?'Enter the reference viscosity only after the group is locked. Oil values vary by bottle and temperature.':'Use a blind sample code. The estimator never receives the fluid name.')+'</p>'+
   form('setup',grid((known?pick('Sample profile','profile',lib.profiles.slice(0,-1)):'')+input(known?'Batch or bottle ID':'Blind sample ID','batch')+input('Operator','operator')+
    '<label>Apparatus<select name="apparatus">'+S.apparatus.map(a=>'<option value="'+h(a.id)+'">'+h(a.name)+'</option>').join('')+'</select></label>'+
    input('Setup revision or photo ID','setup_revision')+input('Measured density (kg/m³)','density','number','','required min="770" max="1280"')+
    input('Density uncertainty (± kg/m³)','uncertainty','number','','required min="0.001"')+input('Density method / source','density_source')+
    input('Density measured at (°C)','temperature_c','number')+input('Temperature uncertainty (± °C)','temperature_uncertainty_c','number','','required min=".001" max="5"')+
    pick('Required free releases','group_size',[3,2],3)+pick('Maximum attempts','max_attempts',[3,4,5,6,9,12],6))+
    '<p class="hint">Use three for slow returns. Two is for oscillating samples only. The first qualifying group is locked in capture order. Measure density independently.</p>'+
    tick('I checked the bottom sensor, mounting, range, assembly, immersion and 30 mm travel. This is a homogeneous sample.','setup_checked',true)+
    submit('Save setup and prepare recording')))
 }
 function graph(c,title='First release',comparison=null){
  if(!c?.raw?.length)return ''
  const left=c.raw[0][0],right=c.raw.at(-1)[0],X=t=>40+900*(t-left)/(right-left)
  function panel(data,cols,label,units='counts'){
    if(!data?.length)return ''
    let values=data.flatMap(a=>cols.map(([i])=>a[i])).filter(Number.isFinite)
    const lo=Math.min(0,...values),hi=Math.max(0,...values),Y=v=>130-116*(v-lo)/(hi-lo||1)
    return '<p>'+label+' · '+h(show(lo))+' to '+h(show(hi))+' '+units+'</p><svg role="img" aria-label="'+h(label)+'" class="plot" viewBox="0 0 960 160"><path stroke="#a6b7bd" d="M40 '+Y(0)+'H940"/>'+
      cols.map(([i,color])=>'<path fill="none" stroke="'+color+'" stroke-width="1.9" d="'+data.map(a=>X(a[0]).toFixed(2)+','+Y(a[i]).toFixed(2)).join(' ').replace(/^/,'M')+'"/>').join('')+
      '<path stroke="#aa5816" stroke-dasharray="4 3" d="M'+X(0)+' 6V132"/>'+[0,5,10,15].filter(t=>t<=right).map(t=>'<text fill="#314956" x="'+X(t)+'" y="151">'+(t?t+' s':'Release')+'</text>').join('')+'</svg>'
  }
  return card(title+' · '+(c.regime||'unresolved'),panel(c.raw,[[1,'#a55a12'],[2,'#2164ad'],[3,'#007c70']],'X orange · Y blue · Z teal')+
     panel(c.fit,[[1,'#007c70'],[2,'#bc561b']],'Signed projection teal · model orange')+panel(c.fit,[[4,'#7043a0']],'Residual')+
     panel(comparison?.series,[[1,'#2164ad'],[2,'#007c70']],'Recorded blue · simulated teal','normalized')+
     panel(comparison?.series,[[3,'#7043a0']],'Recorded minus simulated','normalized')+
     '<small>Times relative to observed release. Display sampled for readability. Cycle period '+show(c.period_s,'s')+'.</small>')
 }
 function result(p,temp){
  if(!p)return ''
  const metric=(label,v,u)=>'<div><div class="label">'+label+'</div><span class="num">'+show(v,u)+'</span></div>'
  return '<section class="result"><div class="label">'+h(p.scope)+' · '+h(p.version)+' · research only</div>'+
    (p.research_cP?grid(metric('Dynamic',p.research_cP,'cP')+metric('Kinematic',p.research_cSt,'cSt')+metric('Temperature',p.temperature_c??temp,'°C')):'<h2>Estimate withheld</h2>')+
    '<p>'+h(p.reason)+' · Verified viscosity unavailable. Speed (m/s) unavailable without a validated position scale.</p>'+
    (p.low_cP?'<p>Simulation band '+show(p.low_cP)+' – '+show(p.high_cP,'cP')+'. Physical uncertainty remains unresolved.</p>':'')+
    (p.control_releases?'<p>'+p.control_releases+' virtual calibration releases · '+p.query_releases+' virtual query releases · six density readings</p>':'')+'</section>'+
    card('What supports this estimate?',(p.assumptions?'<p>'+h(p.assumptions)+'</p>':'')+
      line('Fitted loss time',show(p.loss_s,'s'))+line('Repeat spread · log loss SD',show(p.log_loss_repeat_sd))+
      (p.density_scenarios?.length?fold('Density sensitivity · same observations',p.density_scenarios.map(s=>line(show(s.density_kg_m3,'kg/m³'),show(s.cP,'cP')+' · '+show(s.cSt,'cSt'))).join('')):'')+
      (p.expert_raw_cP?fold('Model comparison · before clipping',Object.entries(p.expert_raw_cP).map(([k,v])=>line(k,show(v,'cP'))).join('')):'')+
      (p.comparison?fold('Earlier Studio estimator · separate releases',p.comparison.map((r,i)=>line('Release '+(i+1)+' · '+(r.route||r.status),show(r.diagnostic_cP,'cP'))).join('')):'')+
      (p.shadow?line('Local research comparison',show(p.shadow.research_cP,'cP')):'')+
      (p.dry_check?'<p class="hint">'+h(p.dry_check)+'</p>':'')+fold('Numerical record',json(p)))
 }
 function reference(probe=null){
  return form('reference',grid(input('Reference (cP)','cp','number')+input('Reference uncertainty (± cP)','uncertainty_cp','number')+
    (probe==null?input('Reference temperature (°C)','temperature_c','number'):'<input type="hidden" name="temperature_basis" value="recorded probe">')+input('Optional check (cSt)','cst','number','','min="0"')+
    pick('Reference class','source_class',['estimated','measured','documented','interpolated','unknown'])+input('Source / certificate','source')+
    input('Custody / lot record','custody')+ (probe==null?input('Reference operator','operator'):''))+
    tick('This was measured independently of this result.','independent')+tick('A traceable certificate covers this batch and temperature.','certified')+submit(probe==null?'Record separate reference':'Save reference at '+show(probe,'°C')))
 }
 const explanations=new Map()
 let requestReplay=false
 const section=()=>screen==='simulate'?'simulation':screen==='session'?report?.experiment?.metadata?.studio?.mode||'records':screen==='replay'?'records':'exhibition'
 const title=()=>({calibrate:'Calibration',sample:'Test fluid',records:'Analysis & library',simulation:'Simulation'})[section()]||'Exhibition'
 function analyst(o){
  const p=o.prediction,d=p?.direct,last=o.reviews.at(-1),n=o.reviews.filter(r=>!r.reasons.length).length
  const next=o.attempts[o.reviews.length]
  const lines=[]
  if(last?.reasons.length)lines.push('Last attempt excluded. '+last.reasons.join(' '))
  if(next)lines.push(next.usable?'Check the release below before including it.':'Keep the recording as excluded. '+next.reason)
  else if(!p){
   const a=o.experiment.metadata.exhibition
   lines.push(o.reviews.length>=a.max_attempts?'Attempt limit reached. Inspect the traces and start another session.':
    (a.group_size-n)+' eligible releases still needed. Return the ball to equilibrium before recording.')
  }else{
   if(d?.nearest)lines.push('Closest response to '+d.nearest.name+' at a log distance of '+show(d.nearest.distance)+'.')
   if(d?.estimate&&p.research_cP){
    const ratio=p.research_cP/d.estimate.cp
    lines.push('Study 38 is '+show(ratio)+'× the direct estimate.'+(ratio<.67||ratio>1.5?' Check density, temperature and the rig against an independent control.':' Agreement alone cannot establish accuracy.'))
   }else lines.push(d?.reason||p.reason)
   if(o.experiment.metadata.studio?.mode==='calibrate'&&!o.reference)lines.push('Use the independent value at the recorded temperature to complete calibration.')
  }
  return card('Automatic analysis',lines.map(t=>'<p>'+h(t)+'</p>').join('')+
    (p?'<div id="lab-auto" aria-live="polite">Local numerical checks complete.</div>':''))
 }
 const describe=a=>'<p>'+h(a.event==='selection'?(a.model||'Local AI')+' · selected numerical tools':'Offline numerical analysis')+'</p>'+
  Object.values(a.cards||{}).map(c=>fold(c.title,'<p>'+h(c.text)+'</p>'+(c.facts||[]).map(f=>line(f.label,(f.value??'Unavailable')+' '+(f.unit||''))).join(''))).join('')
 function auto(){
  if(S.page!=='exhibition')return
  if(screen==='replay'&&requestReplay&&lib){
   requestReplay=false
   if(lib.private_replay&&!report&&!abort)setTimeout(()=>{if(screen==='replay'&&S.page==='exhibition')act(()=>runLab({}))},0)
  }
  const box=document.getElementById('lab-auto'),p=report?.prediction
  if(!box||screen!=='session'||!p||S.status?.busy||S.status?.raw?.active)return
  const key=session+'|'+p.lock_hash+'|'+!!report.reference
  if(!explanations.has(key)){
   if(explanations.size>=20)explanations.delete(explanations.keys().next().value)
   explanations.set(key,api(endpoint+'explain/'+session,'POST',{}).then(describe).catch(()=>{
    explanations.delete(key)
    return '<p>Numerical checks complete. Local language model unavailable.</p>'
   }))
  }
  explanations.get(key).then(html=>{if(box.isConnected)box.innerHTML=html})
 }
 function state(o){
  const e=o.experiment,a=e.metadata.exhibition,checked=o.reviews.length,next=o.attempts[checked],good=o.reviews.filter(r=>!r.reasons.length).length
  let body=row('<span class="tag">Physical workflow · '+good+' of '+a.group_size+' eligible</span>'+download(e.id))+
    '<p>'+h(a.profile)+' · '+h(a.batch)+' · '+show(e.density,'kg/m³')+' · '+checked+' of '+a.max_attempts+' attempts reviewed</p>'
  if(o.prediction)body+=e.metadata.studio?.mode==='calibrate'&&!o.reference?
    '<p>Result locked. Add the independent viscosity below to finish.</p>':'<p>Group locked. Start a fresh session for a separate check.</p>'
  else if(checked>=a.max_attempts)body+='<p>Attempt budget reached. Review exclusions before starting again.</p>'
  else if(next)body+=form('review','<p><b>Attempt '+(checked+1)+'</b> · '+h(next.source)+' · observed release '+show(next.release_s,'s')+'</p><p>'+h(next.reason)+'</p>'+
   input('Trial name','trial_name','text',e.label+' · '+String(checked+1).padStart(2,'0'),'required maxlength="120"')+
   fold('Add an observation',grid(input('Optional manual time (device s)','manual_s','number','','min="0"')+input('Contact, tilt or other note','note','text','','maxlength="200"')))+
   '<p class="hint">Only confirm if the mass moved freely without touching, pushing or guidance. A cue alone is insufficient.</p>'+
   row('<button class="btn btn-primary" type="submit" value="yes" '+(next.usable&&next.source==='physical'?'':'disabled')+'>Confirm free release</button><button type="submit" value="no" class="expo-link">Keep as excluded</button>'))
  else body+=row(btn('Prepare next release','record',true)+(!S.status.connected||S.status.demo?'<button class="expo-link" data-act="open-connect">Connect physical device</button>':''))
  const main=card(e.metadata.studio?'Release progress':e.label,body)
  const kind=e.metadata.studio?.mode==='calibrate'
  const attach=o.prediction&&!o.reference&&kind?
   card('Complete calibration · independent reference','<p>Use the certificate or measured value at '+show(o.prediction.temperature_c,'°C')+'. The recorded prediction stays unchanged.</p>'+reference(o.prediction.temperature_c)):''
  const details=o.prediction?.direct?fold('Study 38 and numerical record',result(o.prediction)):result(o.prediction)
  const visible=o.reanalysis?directResult(o.reanalysis,false,o.ranking)+fold('Original locked result',directResult(o.prediction,false,o.original_ranking)):directResult(o.prediction,false,o.ranking)
  return visible+main+attach+analyst(o)+details+graph(o.chart,next?'Current attempt':'Last attempt')+
    (o.prediction?(o.reference?card('Recorded reference · '+o.reference.source_class,line('Reference',show(o.reference.cp,'cP'))+line('Prediction minus reference',show(o.prediction.research_cP?o.prediction.research_cP-o.reference.cp:null,'cP'))+
     '<p>'+h(o.candidate?.reason||'Checking independent controls…')+'</p>'+row(btn('Refresh','refresh')+(o.candidate?.eligible?btn('Approve shadow comparison','approve'):'')+(o.active?btn('Roll back comparison','rollback'):''))+fold('Calibration evidence',json(o.candidate))):
     kind?'':card('Separate reference',a.profile==='Blind sample'?fold('Add an independently tested reference later',reference()):reference())):'')+
    (o.prediction?.research_cP?card('Uncertainty analysis',fold('Explore assumptions without changing the lock',form('budget',budgetFields()+submit('Calculate sensitivity')+'<div data-budget aria-live="polite"></div>'))):'')+
    card('Release log',trialDetails(o)+
    row(btn('Explain with local AI','ai')+btn('Refresh','refresh'))+'<div id="expo-ai" aria-live="polite"></div>')
 }
 function budgetFields(a={}){
  return '<p>Optional sensitivity analysis. Enter independent standard deviations. Percentages apply to log values. Leave unknown effects at zero to omit them. Temperature slopes share one thermometer error.</p>'+grid([
    ['density','Density (kg/m³)'],['dry_us','Dry loss (µs)'],['setup_pct','Setup effect on loss (%)'],['repeat_pct','Group fit uncertainty (%)'],['scale_pct','Scale effect on loss (%)'],['reference_pct','Reference bias (%)'],['temperature','Temperature (°C)'],['rho_per_c','Density slope (kg/m³ per °C)'],['cp_pct_per_c','Viscosity slope (% per °C)']
  ].map(([k,l])=>input(l,'sd_'+k,'number',a?.[k]??0)).join(''))
 }
 function spread(b){
  if(!b)return ''
  return '<h3>Conditional sensitivity</h3><p>'+h(b.scope)+'</p>'+line('Draws in range',b.used+' / '+b.inputs.draws)+
    (b.values||[]).map(([x,y],i)=>line('Percentile '+b.percentiles[i],show(x,'cP')+' · '+show(y,'cSt'))).join('')
 }
 function simulationOptions(a){
  const wave=!a.mode||a.mode==='waveform',single=!a.design||a.design==='single',catalog=a.family==='catalog'
  const section=(name,on,html)=>'<div data-section="'+name+'" '+(on?'':'hidden')+'>'+html+'</div>'
  const option=(k,label,sel)=>'<option value="'+h(k)+'" '+(String(k)===String(sel)?'selected':'')+'>'+h(label)+'</option>'
  const selector=(l,k,list)=>'<label>'+l+'<select name="'+k+'">'+list.map(([v,s])=>option(v,s,a[k])).join('')+'</select></label>'
  const fields=arr=>grid(arr.map(([k,v,l])=>input(l,k,'number',a[k]??v,v===''?'placeholder="Family default"':'required')).join(''))
  const advanced=fields([['stroke_mm',30,'Stroke (mm)'],['gap_mm',150,'Gap (mm)'],['noise',7,'Noise SD (counts)'],['kick',0,'Kick (1/s)'],['mass_kg',.063333333,'Mass (kg)'],['added_mass',.08,'Added mass fraction'],['stiffness','','Spring (N/m)'],['memory','','Memory fraction (0–1)'],['quadratic','','Quadratic drag (0–0.2)'],['cubic','','Cubic stiffness (−0.1–0.2)'],['jitter_ms',0,'Clock jitter SD (0–2 ms)'],['drift',0,'X drift (counts/s)'],['lateral',0,'Lateral fraction (0–0.5)'],['drop_probability',0,'Drop probability (0–0.2)'],['thermometer_sd',0,'Thermometer SD (°C)']])
  return grid(selector('Observation mode','mode',[['waveform','Full sensor waveform'],['8','8 controls · partly inferred'],['15','15 controls · direct'],['17','17 controls · adaptive']])+
    input('Reproducible seed','seed','number',a.seed??38,'min="0" max="2147483648" required')+
    section('design',wave,selector('Experiment','design',[['single','One liquid · three releases'],['grid','20 viscosity levels'],['curve','20 on a perturbed curve'],['memory','20 with drag and memory'],['transport','20 finite magnet challenges'],['shift','20 on a shifted rig'],...(lib.private_shift?[['templates','12 private residual challenges']]:[]),['catalog','18 tabulated conditions'],['outside','12 outside design limits']])) )+
    section('single',single||!wave,
     grid(selector('Virtual setup','family',[['measured','Nominal measured rig'],['fitted','Sample fitted rig distribution'],['dry','Dry apparatus check'],['curve','Perturbed response'],['memory','Nonlinear with memory'],['transport','Finite magnet'],['shift','Shifted readout'],['catalog','Tabulated material']])+
        input('Density SD (kg/m³)','density_sd','number',a.density_sd??2,'min="0" max="100" required'))+
     section('manual',!catalog&&a.family!=='dry',grid(input('Target viscosity (cP)','cp','number',a.cp??63,'required min=".2" max="14000"')+
        '<label>Log scale · 0.3 to 10,000 cP<input aria-label="Log viscosity" data-log type="range" min="-0.522879" max="4" step="any" value="'+Math.log10(a.cp??63)+'"></label>'+
        input('Density (kg/m³)','rho','number',a.rho??843,'required min="770" max="1280"')))+
     section('catalog',catalog,'<label>Virtual condition<select name="condition">'+lib.catalog.map(c=>option(c.id,c.fluid+' · '+show(c.temp,'°C')+' · '+show(c.cp,'cP'),a.condition??5)).join('')+'</select></label>'+
       '<label class="tick"><input name="interpolate" type="checkbox" '+(a.interpolate?'checked':'')+'>Interpolate at the temperature below within this material’s table</label>')+
     input('Temperature context (°C)','temperature_c','number',a.temperature_c??20,'min="0" max="90" required')+
     section('geometry',wave,fold('Geometry, noise and initial conditions',advanced)))+
    section('sweep',wave&&!single,'<p>A panel uses its own rig and independent liquid draws. Change the seed to select a new panel. Catalog panels cycle through 11 sets. Scores include all returned cases, with holds counted separately.</p>')+
    section('wave',wave,grid(pick('Fault or imposed movement','fault',['none','clip','dropout','lateral','sticking','drift','jitter','ramp','double pull','forced mimic','guided','no motion','exponential','half cosine','away','abrupt','cubic','sigmoid'],a.fault)+
      (lib.comparison_groups.length?selector('Overlay the first release','replay_case',[['','No comparison'],...lib.comparison_groups.map(r=>[r.case,'Historical · '+r.ids.join(' / ')])]):''))+
      fold('Sensitivity of the first estimate',budgetFields(a.budget))+
      '<p>Dry check · 9.05538 N/m predicts 1.903 Hz. The recorded 1.3856 Hz still needs an independent check.</p>')+
    section('fast',!wave,'<p>Fast protocols use virtual triplet losses only. Manual or tabulated viscosity and density set the query. No waveform or physical calibration.</p>')+
    '<small>Design range 0.3–10,000 cP. Results are research estimates only. A good waveform fit cannot establish accuracy.</small>'+
    fold('Repeat an exported simulation','<label>Load settings only<input type="file" accept=".json" data-sim-file></label>')
 }
 function audit(o){
  const p=o.performance,c=o.comparison,m=o.alignment
  return (p&&p.cases>1?card('Virtual study · '+p.cases+' liquids',
   line('Returned / withheld',p.returned+' / '+p.withheld)+line('Outside the design range',p.outside)+
   line('Mean absolute error · returned only',show(p.mape_returned_pct,'%'))+
   line('90th percentile error · returned only',show(p.p90_returned_pct,'%'))+
   fold('Compare each prediction with virtual truth',o.cases.map(x=>line(x.case+' · target '+show(x.target_cP,'cP'),x.research_cP?show(x.research_cP,'cP'):x.reason)).join(''))+
   '<p>The result and chart below show the first case.</p>'):'')+
   (c?card('Historical overlay · first releases',c.reason?h(c.reason):
     line('Normalized RMS difference',show(c.normalized_rms))+line('XYZ RMS differences (counts)',c.xyz_rms_counts.map(n=>show(n)).join(' / '))+
     ['recorded','simulated'].map(k=>line(k+' · magnetic decay and period',show(c[k].beta_per_s,'1/s')+' · '+show(c[k].period_s,'s'))).join('')):'')+
   (o.sensitivity?card('Scenario assumptions',spread(o.sensitivity)):'')
 }
 function lab(){
  const sim=screen==='simulate',o=report,a=scenario
  const options=sim?simulationOptions(a):
    (lib.private_replay?grid('<label>Historical group<select name="case">'+(o?.cases||[]).map(v=>'<option value="'+h(v.case)+'" '+(v.case===o.case?'selected':'')+'>'+h(v.group.join(' · '))+'</option>').join('')+'</select></label>'+
     pick('Playback fault','fault',['none','clip','dropout','jitter','double pull'],o?.fault))+
     '<p>C / W water · O sunflower · A / M SAE 50. Groups overlap. These are calibration replays, not independent accuracy tests.</p>':
     '<p>Private recordings are kept on the original PC. Select the kit’s vs-inputs.json file for a local arithmetic replay or try the simulator.</p>'+input('Private recording export','file','file'))
  return card(sim?'Simulation only':'Historical replay only',form('lab','<fieldset style="border:0;padding:0;min-width:0" '+(abort?'disabled':'')+'>'+options+row(submit(sim?'Run simulation':'Recalculate replay')+(o?btn('Export JSON','save'):''))+'</fieldset>'+(abort?'<p role="status">Computing locally…</p>'+btn('Stop','stop'):'')))+'<div class="lab-results">'+
   (o?.parity?card('Historical research estimates · zero approvals',json(o.parity)):o?
   (o.score?audit(o):'')+(sim?'':directResult(o.prediction,true))+result(o.prediction,o.temperature_c??o.score?.indicated_temperature_c)+graph(o.chart,'First release',o.comparison)+
   (o.score?card('Simulation audit',fold('Reveal simulated truth after prediction',json(o.score))+
      line('Matched / total rigs',o.alignment.usable+' / '+o.alignment.rigs)+line('Effective number of rigs',show(o.alignment.effective))+
      fold('Setup alignment · weights and exclusions',json(o.alignment))+fold('Legacy window comparison',json(o.legacy_alignment))+'<p>'+h(o.temperature_note)+'</p>'):
      card('All 32 original attempts',fold('19 usable motions · 13 historical exclusions · no approvals',o.attempts.map(v=>line(v.id+' · '+v.temp+' °C',v.usable?'Motion usable':v.reason)).join('')))):'')+'</div>'
 }
 async function page(){
   try{
    lib=await api(endpoint+'library')
    if(screen==='session')report=await api(endpoint+'session/'+session)
    return '<div class="expo">'+headers()+
      (!lib.available?'<p class="warnbox">Model unavailable. Restore the matching model files before collecting.</p>':'')+
      (screen==='start'?home():screen==='session'?state(report):['simulate','replay'].includes(screen)?lab():setup())+'</div>'
   }catch(e){return '<div class="expo">'+btn('Exhibition home','start')+'<p role="alert">'+h(e.message)+'</p></div>'}
 }
 async function prepare(id){
    if(!S.status.connected||S.status.demo)throw Error('Connect the physical ESP32 before starting a release.')
    const status=await api('/reset-step','POST',{experiment_id:id})
    session=id
    Object.assign(S,{kind:'unknown',experimentId:id,wizardStep:1,holdError:'',awaitingCapture:false,status})
    navigate('test')
 }
 async function act(fn){
   if(busy)return
   busy=true
   const node=document.querySelector('.expo')
   if(node){node.setAttribute('aria-busy','true');node.insertAdjacentHTML('afterbegin','<p role="status" id="expo-progress">Working locally…</p>')}
   try{await fn()}catch(e){if(e.name!=='AbortError')toast(e.message,'error')}
   finally{busy=false;node?.removeAttribute('aria-busy');document.getElementById('expo-progress')?.remove()}
 }
 async function runLab(data){
    report=null
    abort=new AbortController()
    if(screen==='simulate')scenario=data
    const target=screen
    const active=abort
    try{
      await render()
      const r=data.file?{parity:await api(endpoint+'parity','POST',JSON.parse(await data.file.text()),2200,abort.signal)}:
        await api(endpoint+target,'POST',data,2200,abort.signal)
      if(!active.signal.aborted&&S.page==='exhibition'&&screen===target)report=r
    }finally{
      abort=null
      if(S.page==='exhibition'&&screen===target)await render()
    }
 }
 function readBudget(d){
  const b={}
  for(const k of Object.keys(d)){
    if(k.startsWith('sd_')){b[k.slice(3)]=d[k];delete d[k]}
  }
  return b
 }
 document.addEventListener('change',ev=>{
   if(!ev.target.matches('[data-sim-file]')||!ev.target.files.length)return
   act(async()=>{
     const file=ev.target.files[0]
     if(file.size>4000000)throw Error('Select an exported simulation JSON.')
     const item=JSON.parse(await file.text())
     if(!['exhibition-sim-1','exhibition-sim-2'].includes(item.schema)||!item.config)throw Error('Select an exported simulation.')
     const data=await api(endpoint+'scenario','POST',item.config)
     if(!lib.comparison_groups.some(c=>c.case===data.replay_case))data.replay_case=''
     if(data.design==='templates'&&!lib.private_shift)throw Error('These private residuals are on the original PC. Choose the independent shifted rig instead.')
     scenario=data;report=null;await render()
   })
 })
 document.addEventListener('input',ev=>{
   const f=ev.target.closest('form[data-exform=lab]')
   if(!f||screen!=='simulate')return
   const e=f.elements
   const wave=e.mode.value==='waveform',single=!wave||e.design.value==='single',catalog=e.family.value==='catalog'
   const visible={design:wave,single,catalog,manual:!catalog&&e.family.value!=='dry',geometry:wave,sweep:!single,wave,fast:!wave}
   f.querySelectorAll('[data-section]').forEach(n=>n.hidden=!visible[n.dataset.section])
   f.querySelectorAll('input,select').forEach(n=>n.disabled=!!n.closest('[data-section][hidden]'))
   const slider=f.querySelector('[data-log]')
   if(ev.target===e.design&&e.design.value!=='single'&&!['none','lateral','clip','dropout','sticking','drift','jitter','ramp','double pull'].includes(e.fault.value))e.fault.value='none'
   if(ev.target===slider)e.cp.value=Number((10**Number(slider.value)).toPrecision(5))
   if(ev.target===e.cp&&e.cp.valueAsNumber>0)slider.value=Math.log10(e.cp.valueAsNumber)
   if(report){
     report=null;f.closest('.expo').querySelectorAll('[data-ex=save],.lab-results').forEach(n=>n.remove())
   }
 })
 document.addEventListener('click',async ev=>{
    const b=ev.target.closest('[data-ex]');if(!b)return
    const k=b.dataset.ex
    if(k==='stop'){b.disabled=true;abort?.abort();report=null;return}
    await act(async()=>{
      if(k==='session'){session=b.dataset.id;return go('session')}
      if(k==='replay'){await go(k);if(lib.private_replay)await runLab({});return}
      if(k==='record')return prepare(session)
      if(k==='refresh')return render()
      if(k==='approve'||k==='rollback'){await api(endpoint+'model/'+session,'POST',{action:k,version:k==='approve'?report.candidate.version:report.active});return render()}
      if(k==='save'){
        const link=document.createElement('a')
        link.href=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json'}))
        link.download='VibraSense-'+screen+'.json';link.click();setTimeout(()=>URL.revokeObjectURL(link.href),2000);return
      }
      if(k==='ai'){
        const box=document.getElementById('expo-ai')
        box.innerHTML='<p>Checking local tools…</p>'
        const a=await api(endpoint+'explain/'+session,'POST',{})
        box.innerHTML='<p>'+h(a.model||a.message||'Local numerical tools')+'</p>'+Object.values(a.cards||{}).map(c=>'<h3>'+h(c.title)+'</h3><p>'+h(c.text)+'</p>'+c.facts.map(f=>line(f.label,(f.value??'Unavailable')+' '+(f.unit||''))).join('')).join('')
        return
      }
      return go(k)
    })
 })
 document.addEventListener('submit',ev=>{
   const f=ev.target,kind=f.dataset.exform
   if(!kind)return
   ev.preventDefault()
   act(async()=>{
    const d=Object.fromEntries(new FormData(f))
    for(const el of f.elements){
      if(!el.name)continue
      if(el.type==='number')d[el.name]=el.value===''?null:el.valueAsNumber
      if(el.type==='checkbox')d[el.name]=el.checked
    }
    if(kind==='budget'){
      const box=f.querySelector('[data-budget]')
      box.textContent='Computing…'
      try{box.innerHTML=spread(await api(endpoint+'sensitivity/'+session,'POST',readBudget(d)))}
      catch(e){box.textContent='Unavailable';throw e}
      return
    }
    if(kind==='lab'){
      if(screen==='simulate'){
        const budget=readBudget(d)
        if(!d.design)d.design='single'
        if(d.mode!=='waveform'){
          d.design='single';d.fault='none';d.replay_case=''
          if(d.family!=='catalog')d.family='measured'
        }else if(Object.values(budget).some(v=>v!==0)){
          d.budget={...budget,seed:d.seed}
        }
        if(d.design!=='single')d.family='measured'
        if(d.family!=='catalog'||!d.condition){delete d.condition;delete d.interpolate}
        for(const el of f.elements){
          if(el.name&&el.closest('[data-section][hidden]')&&!['design','family','fault','replay_case'].includes(el.name))delete d[el.name]
        }
      }
      return runLab(d)
    }
    if(kind==='setup'){
      const {apparatus,density,uncertainty,...plan}=d
      plan.profile=plan.profile||'Blind sample'
      plan.group_size=Number(plan.group_size);plan.max_attempts=Number(plan.max_attempts)
      const e=await api('/experiments','POST',{kind:'unknown',name:plan.profile+' · '+plan.batch,apparatus,density,density_uncertainty:uncertainty,temperature:plan.temperature_c,method:'direct',release_mm:30,post_seconds:20,target_trials:plan.group_size,exhibition:plan})
      session=e.id;await refreshData();return go('session')
    }
    if(kind==='review'){
      d.trial=report.attempts[report.reviews.length].id;d.free_release=ev.submitter?.value==='yes'
    }
    await api(endpoint+kind+'/'+session,'POST',d)
    await render()
    if(kind==='review'||kind==='reference')window.scrollTo(0,0)
   })
 })
 function reviewLink(id){
   return '<div class="expo">'+card('Review this release','<p>The original recording is saved. Confirm whether the release was free before starting another.</p>'+row(btn('Review release','session',true,'data-id="'+h(id)+'"')+download(id)))+'</div>'
 }
 return {page,reviewLink,section,title,auto,
   prepare,open:id=>{session=id;return go('session')},simulate:()=>go('simulate'),
   replay:()=>{requestReplay=true;return go('replay')},
   reset(){screen='start';report=null;requestReplay=false}
 }
}
