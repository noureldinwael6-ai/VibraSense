'use strict';
const el=id=>document.getElementById(id);
const value=id=>el(id).value.trim();
const numeric=id=>value(id)===''?null:Number(value(id));
const button=op=>document.querySelector('[data-op="'+op+'"]');
let state={}, reviewed='', preview='';
const fields={
 name:'Setup name',chip:'Sensor chip',range:'Sensor range (with unit)',odr:'Output data rate (Hz)',firmware:'Firmware as reported by device',magnet:'Magnet identifier',orientation:'Magnet and sensor orientation',mount:'Mount identifier',spring:'Spring identifier',evidence:'Instrument IDs and measurement notes',
 mass_g:'Moving mass (g)',mass_u_g:'Mass uncertainty (g)',sphere_diameter_mm:'Sphere diameter (mm)',length_u_mm:'Length uncertainty (mm)',vessel_mm:'Vessel inside diameter (mm)',fill_mm:'Fill depth (mm)',immersion_mm:'Sphere centre depth at rest (mm)',clearance_mm:'Minimum free travel from rest (mm)',rod_diameter_mm:'Rod diameter (mm)',rod_length_mm:'Wetted rod length (mm)',wet_magnet_radius_mm:'Wetted magnet radius (mm)',temperature_u_C:'Thermometer uncertainty (°C)'};
placementForm(el('placement'));
for(const [key,label] of Object.entries(fields)){
 const wrap=document.createElement('label'),input=document.createElement('input');
 wrap.textContent=label;input.name=key;input.required=true;
 if(/_(g|mm|C)$/.test(key)){input.type='number';input.step='any'}
 wrap.append(input);el('dimensions').append(wrap);
}
function options(id,items){
 const old=value(id);el(id).replaceChildren(...items.map(([key,label])=>new Option(label,key)));
 if(items.some(([key])=>key===old))el(id).value=old;
}
async function request(path,body){
 const res=await fetch('/api/calibration-hub'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
 // Preserve the server's numeric representation across the hashed bundle round trip.
 if(res.ok&&path==='/export')return res.blob();
 const data=await res.json();if(!res.ok)throw Error(data.detail||'Request failed');return data;
}
function response(target,message,data=null,failed=false){
 const box=target.closest('details')||target.closest('section');let out=box.querySelector('.response');
 if(!out){out=document.createElement('div');out.setAttribute('aria-live','polite');box.append(out)}
 out.className='response'+(failed?' failed':'');out.textContent=message;
 if(data?.metrics?.checks){
  const list=document.createElement('ul');
  const number=x=>Number.isFinite(x)?Number(x.toPrecision(4)):'unavailable';
  const percent=x=>Number.isFinite(x)?number(100*x)+'%':'unavailable';
  for(const c of data.metrics.checks){
   const li=document.createElement('li');
   li.textContent='error_mm' in c?
    c.role+' · '+(c.session?c.session.date+' '+c.session.name+' · ':'')+number(c.z)+' mm · error '+number(c.error_mm)+' mm · ruler uncertainty '+number(c.ruler_u_mm)+' mm '+(c.reason||''):
    c.fluid+' · '+c.role+' · reference '+number(c.reference_cP)+' cP · estimate '+number(c.mean_cP)+' cP · bias '+percent(c.bias_fraction)+' · CV '+percent(c.cv)+' · '+(c.passed&&c.covered?'passed':'check coverage and repeatability');
   list.append(li);
  }
  list.className='check-results';out.append(list);
 }
 if(data){const details=document.createElement('details'),summary=document.createElement('summary'),pre=document.createElement('pre');
 summary.textContent='Evidence and numerical details';pre.textContent=JSON.stringify(data,null,2);
 details.className='advanced-only';details.append(summary,pre);out.append(details)}
}
function flowFields(){
 const law=value('flowLaw'),model=law==='rate_dependent';
 el('flowConditions').hidden=!law;
 el('rateParameters').hidden=!model;
 el('campaignRole').disabled=model;
 if(model)el('campaignRole').value='diagnostic';
}
el('flowLaw').onchange=flowFields;
function campaignDefaults(){
 const g=state.experiments?.find(x=>x.id===value('exp'));
 el('fluid').value=g?.fluid||'';el('source').value=g?.reference_source||'';
 el('flowEvidence').hidden=g?.kind!=='known';
 for(const id of ['flowLaw','flowBasis','flowMin','flowMax','flowRate','flowIndex','flowTime'])el(id).value='';
 flowFields();
 el('campaignRole').value=({air:'diagnostic',unknown:'diagnostic',blind:'holdout'})[g?.kind]||'training';
}
function revisions(){
 const method=value('method'),active=state.active[method];
 el('rulerSelection').hidden=method!=='ruler';
 options('revision',state.versions.filter(v=>v.method===method).map(v=>[v.id,v.created+' · '+v.id.slice(0,10)+' · '+(v.id===active?'active':v.passed?'passed checks':'gates failed')]));
 reviewed='';button('approve').disabled=true;
}
async function refresh(sid=localStorage.getItem('vs_m3_setup')||''){
 state=await request('?setup='+encodeURIComponent(sid));
 options('rig',[['','Choose a measured setup'],...state.setups.map(r=>[r.id,r.name+' · '+(state.setups.indexOf(r)+1)])]);
 el('rig').value=state.setups.some(r=>r.id===sid)?sid:'';
 const rig=state.setups.find(r=>r.id===sid),p=rig?.placement;
 const sessions=state.ruler_sessions||[],approved=state.ruler_choice;
 options('trainingSession',[...(sessions.length===1?[]:[['',sessions.length?'Select one training session':'Measure training positions first']]),
  ...sessions.map(g=>[g.id,g.date+' · '+g.name+' · '+g.count+' points'])]);
 el('approvedRuler').textContent=approved?'Selected revision '+approved.revision.slice(0,10)+' · '+approved.session.date+' '+approved.session.name+
  ' · '+approved.hardware.magnet+' · '+approved.hardware.range+' · checked '+approved.applicable_mm.join(' to ')+' mm. Use only a field from the same assembly and background.':
  (p?'Approve a signed ruler for this setup first.':'Legacy origin. For comparison only.');
 el('placementSummary').textContent=rig?.description||'';
 el('coordinateHint').textContent=p?
  'Ruler and imported z_mm use signed travel from equilibrium. Stay above −'+p.up_limit_mm.toFixed(2)+' mm and below +'+p.down_limit_mm.toFixed(2)+' mm. Historical origins are unverified.':
  (rig?'Keep the original legacy ruler origin (0–300 mm).':'Select a setup to see its ruler convention.');
 for(const op of ['history','transfer'])button(op).disabled=!!p;
 el('geometry').open=!value('rig');el('status').textContent=value('rig')?
 (state.counts.point||0)+' ruler points · '+(state.counts.campaign||0)+' campaigns · '+state.versions.length+' revisions':
 'Measure the apparatus to begin. The archive contains '+state.historical.length+' original calibration sources.';
 options('historic',state.historical.filter(r=>r.origin==='historical measured').map(r=>[r.id,r.filename]));
 options('exp',state.experiments.map(r=>[r.id,r.label+' · '+r.kind+' · '+r.status]));campaignDefaults();
 options('samples',state.campaigns.filter(g=>g.role==='diagnostic'&&['unknown','blind'].includes(g.kind_label)).map(g=>[g.experiment,g.fluid+' · '+g.batch+' · '+(state.campaigns.indexOf(g)+1)]));
 el('course').textContent='Physical course tests — '+Object.entries(state.physical_course).map(([k,v])=>k+' ('+v.accepted_releases+' accepted releases)').join(', ')+'.';revisions();
}
el('rig').onchange=async()=>{localStorage.setItem('vs_m3_setup',value('rig'));preview='';button('import').disabled=true;
 el('attest').checked=false;el('fieldVector').value='';el('session').value='';
 document.querySelectorAll('.response').forEach(n=>n.remove());await refresh()};
el('exp').onchange=campaignDefaults;el('method').onchange=revisions;el('revision').onchange=()=>{reviewed='';button('approve').disabled=true};
el('rigForm').onsubmit=async e=>{
 e.preventDefault();const form=e.target,d=Object.fromEntries(new FormData(form));
 try{d.loads=d.loads.trim().split(/\r?\n/).map(line=>{const [direction,extension_mm,mass_g]=line.split(',').map(x=>x.trim());return {direction,extension_mm,mass_g}});
 const r=await request('/setup',d);localStorage.setItem('vs_m3_setup',r.id);await refresh(r.id);
 el('status').textContent='Setup saved · measured stiffness '+r.k_Nm.toPrecision(4)+' N/m. Continue with ruler verification.'}
 catch(err){response(form,err.message,null,true)}
};
async function fileInput(){
 const file=el('archive').files[0];if(!file||file.size>8*1024*1024)throw Error('Select a file up to 8 MiB.');
 const content=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);reader.onerror=reject;reader.readAsDataURL(file)});
 const ext=file.name.split('.').pop().toLowerCase();return {filename:file.name,content,format:['db','sqlite3','sqlite'].includes(ext)?'sqlite':ext,table:value('table'),role:value('importRole'),origin:value('origin'),reference:value('reference'),attest:el('attest').checked};
}
for(const id of ['archive','table','importRole','origin','reference','attest'])el(id).addEventListener('change',()=>{
 preview='';button('import').disabled=true;if(id==='archive')options('table',[]);
});
function summary(op,r){
 if(op==='preview')return r.rows+' rows · '+r.columns.join(', ')+(r.duplicate?' · previously archived':'');
 if(op==='import')return r.rows+' rows archived with the original file.';
 if(op==='point')return 'Saved measured position '+r.z+' mm.';
 if(op==='position')return (r.coordinate?'Calibrated displacement ':'Legacy comparison ')+r.z_mm.toFixed(2)+' mm · uncertainty screen '+r.uncertainty_mm.toPrecision(3)+' mm · checked '+r.applicable_mm.join(' to ')+' mm · revision '+r.revision.slice(0,10)+'. '+r.warning;
 if(op==='register')return r.archived+' releases archived · '+r.eligible+' eligible reference releases.';
 if(op==='report'||op==='build'){
 if(r.method==='ruler'){
  if(!r.ruler_scope)return 'Historical revision. Rebuild with a measured session before use.';
  const g=r.ruler_scope.training_session,m=r.model,h=r.ruler_scope.hardware;
  return g.date+' · '+g.name+' · '+h.mount+' · '+h.magnet+' · '+h.chip+' '+h.range+' · '+h.odr+' · measured '+m.measured_mm.join(' to ')+' mm. '+
    (r.metrics.passed?'Independent gates passed. Inverse reliable inside '+m.applicable_mm.join(' to ')+' mm. ':'Displacement withheld. '+r.metrics.reasons.join(' '))+
    (m.uncertainty_mm!=null?' Combined uncertainty screen '+m.uncertainty_mm.toPrecision(3)+' mm. ':' ')+r.metrics.warning+
    ' Suggested positions (mm) '+r.metrics.next_ruler_mm.join(', ')+'.';
 }
 const m=r.metrics;return (m.passed?'Independent gates passed.':'Independent gates failed.')+' '+(m.checks||[]).length+' withheld checks. '+(m.next_ruler_mm?'Suggested ruler positions (mm): '+m.next_ruler_mm.join(', '):'Training fluid identities: '+m.train_fluids)+'. Review the numerical evidence below.';
 }
 if(op==='approve')return 'Active '+r.method+' revision approved.';
 if(op==='infer')return r.status+' · '+(r.candidate_cP?'candidate '+r.candidate_cP.toPrecision(4)+' cP. ':'')+r.reason;
 if(op==='water')return r.reference_cP.toPrecision(4)+' cP at '+r.temperature_C+' °C · '+r.source;
 if(op==='design')return 'Suggested stroke '+r.recommended.stroke_mm+' mm. '+r.interpretation;
 if(op==='catalog')return r.total+' matching virtual properties. '+r.properties.slice(0,3).map(x=>x.label).join(' · ');
 return r.status||r.interpretation||'Bundle downloaded.';
}
document.addEventListener('click',async e=>{
 const b=e.target.closest('[data-op]');if(!b)return;
 const op=b.dataset.op,sid=value('rig');b.disabled=true;
 if(op==='preview'){preview='';button('import').disabled=true}
 if(op==='report'){reviewed='';button('approve').disabled=true}
 try{
 let d={setup:sid};
 if(!sid&&!['catalog','water'].includes(op))throw Error('Measure or select a setup first.');
 if(['preview','import'].includes(op)){Object.assign(d,await fileInput());if(op==='import'&&!preview)throw Error('Preview the selected file first.')}
 if(op==='point')Object.assign(d,{session:value('session'),role:value('pointRole'),z:numeric('z'),uncertainty:numeric('zu')});
 if(op==='position'){
  const fields=value('fieldVector').split(',');
  if(fields.length!==3||fields.some(x=>!x.trim()||!Number.isFinite(Number(x))))throw Error('Enter three signed counts separated by commas.');
  d.xyz=fields.map(Number);d.revision=state.active.ruler;
 }
 if(op==='history'||op==='transfer'){d.dataset=value('historic');d.confirm=el('confirmGeometry').checked}
 if(op==='water')d.temperature=numeric('refT');
 if(op==='register')Object.assign(d,{experiment:value('exp'),role:value('campaignRole'),fluid:value('fluid'),batch:value('batch'),source:value('source'),truth_cp:numeric('truth'),u_cp:numeric('unc'),reference_T:numeric('refT')});
 if(op==='register'&&value('flowLaw')){
  d.rheology={law:value('flowLaw'),evidence:value('flowBasis'),rate_min_s:numeric('flowMin'),rate_max_s:numeric('flowMax')};
  if(d.rheology.law==='rate_dependent')Object.assign(d.rheology,{
   reference_rate_s:numeric('flowRate'),index:numeric('flowIndex'),tau_s:numeric('flowTime')});
 }
 if(op==='build'){d.method=value('method');if(d.method==='ruler')d.training_session=value('trainingSession')}
 if(['export','report','approve'].includes(op))d.revision=value('revision');
 if(op==='approve'){if(reviewed!==d.revision)throw Error('Review this revision first.');d.approve=true}
 if(op==='bundle'){const f=el('bundleFile').files[0];if(!f||f.size>2000000)throw Error('Choose a calibration JSON bundle up to 2 MB.');d.bundle_json=await f.text()}
 if(op==='infer')Object.assign(d,{experiments:Array.from(el('samples').selectedOptions,x=>x.value),method:value('inference')});
 if(op==='design')Object.assign(d,{density:numeric('rho'),target:numeric('target')});
 if(op==='catalog')d.query=value('query');
 response(b,'Working…');const r=await request('/'+op,d);
 if(op==='preview'){if(r.tables.length)options('table',r.tables.map(t=>[t,t]));preview=r.rows?r.sha256:'';button('import').disabled=!preview}
 if(op==='export'){const a=document.createElement('a'),url=URL.createObjectURL(r);a.href=url;a.download='VibraSense-'+d.revision.slice(0,12)+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
 if(['register','point','import','approve','build','transfer'].includes(op))await refresh(sid);
 if(op==='build')el('revision').value=r.id;
 if(op==='report'){reviewed=d.revision;button('approve').disabled=!r.metrics.passed||(r.method==='ruler'&&!r.ruler_scope)}
 response(b,summary(op,r),op==='export'?null:r);
 if(r.assistant_id)window.mountScientist(b.closest('details').querySelector('.response'),'calibration',r.assistant_id);
 }catch(err){response(b,err.message,null,true)}finally{if(op!=='approve')b.disabled=false}
});
refresh().then(()=>{
 const target=location.hash==='#samples'?el('samples'):location.hash==='#campaigns'?el('exp'):null;
 if(target){target.closest('details').open=true;target.scrollIntoView()}
}).catch(err=>el('status').textContent=err.message);
