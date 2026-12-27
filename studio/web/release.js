'use strict';
const el=id=>document.getElementById(id);
async function api(name,body){
 const response=await fetch('/api/release/'+name,body?{method:'POST',headers:{'Content-Type':'application/json','X-VibraSense':'local-update'},body:JSON.stringify(body)}:{});
 const r=await response.json();if(!response.ok)throw Error(r.detail);return r;
}
async function setup(){
 const {report:r,cases,rig}=await api('cases');
 const cache='vs_provisional_notes_v2';
 const draft=JSON.parse(localStorage.getItem(cache)||'{}');
 for(const [key,v] of Object.entries({...rig.approximate,...rig.unknown})){
  const label=document.createElement('label'),input=document.createElement('input');
  label.textContent=key.replaceAll('_',' ');input.name=key;input.type='number';input.step='any';input.min='0';
  if(key==='uncertainties')input.type='text';
  input.placeholder='Unknown';input.value=draft[key]??v??'';label.append(input);el('notes').append(label);
 }
 el('rig').onsubmit=e=>{e.preventDefault();localStorage.setItem(cache,JSON.stringify(Object.fromEntries(new FormData(e.target))));el('saved').textContent='Provisional notes saved. Measured setups are unchanged.'};
 el('summary').textContent=r.imported+' V3 cases included · '+r.duplicates+' duplicates · '+r.incompatible+' geometry mismatches · '+r.skipped+' sensor or reference exclusions. '+r.other_files+' other sources outside this import.';
 const options=el('scenario'),choose=el('case');
 for(const label of new Set(cases.map(s=>s.scenario)))options.add(new Option(label.replaceAll('_',' '),label));
 options.onchange=()=>{
  choose.replaceChildren();
  cases.forEach((s,i)=>{if(s.scenario===options.value)choose.add(new Option(s.fluid_id+' · '+s.temperature_C+' °C · '+s.stroke_mm+' mm',i))});
  choose.onchange();
 };
 choose.onchange=()=>{
  const s=cases[Number(choose.value)],fmt=x=>Number.isFinite(x)?x.toPrecision(4):'unavailable';
  el('compare').textContent='Synthetic input '+fmt(s.true_mu_cP)+' cP · fractional estimate '+fmt(s.fractional_cP)+' cP · without history '+fmt(s.no_history_cP)+' cP · energy estimate '+fmt(s.energy_cP)+' cP. Source decision '+s.status+'. No physical viscosity or liquid identification.';
  el('details').textContent=JSON.stringify({source:r.source,sha256:r.sha256,geometry:r.geometry,units:r.units,virtual:s},null,2);
 };
 options.onchange();
}
let review=null,port=null;
async function refresh(){
 const s=await api('firmware');port=s.port;
 el('port').textContent=port?port+' · current firmware '+s.version:'No physical board selected. Connect in Studio first.';
 el('inspect').disabled=!port;
}
async function action(mode){
 const status=el('status'),selected=port;
 if(mode==='inspect'&&!confirm('Authorize read-only inspection and resets on '+selected+'? Confirm ESP32 Dev Module, safe wiring, 4 MB and no unsaved recording.'))return;
 if(mode==='write'&&(!review||review.port!==selected||prompt('Confirm '+review.mac+' on '+selected+'. Type WRITE '+selected+' to authorize writing app0 only.')!=='WRITE '+selected))return;
 const token=review?.token;review=null;
 for(const k of ['dry','inspect','write'])el(k).disabled=true;
 el('cancel').disabled=mode==='dry';status.textContent='Checking release…';
 const timer=setInterval(async()=>{try{const s=await api('firmware');status.textContent=s.progress;if(s.writing)el('cancel').disabled=true}catch{}},650);
 try{
  const r=await api('firmware',{mode,port:selected,confirmation:mode+' '+selected,token});
  if(r.token){review=r;el('write').disabled=false}
  status.textContent=r.uploaded?'Verified updated firmware '+r.version:r.token?'Review '+r.port+' · '+r.mac+' · backup '+r.backup+'. Write confirmation expires in three minutes.':'Package hashes verified · '+r.bytes+' bytes at 0x10000. No board accessed.';
 }catch(e){status.textContent=e.message+' Check the connection and retry inspection.'}
 finally{clearInterval(timer);el('cancel').disabled=true;el('dry').disabled=false;await refresh()}
}
for(const id of ['dry','inspect','write'])el(id).onclick=()=>action(id);
el('cancel').onclick=()=>api('firmware',{mode:'cancel'}).catch(e=>el('status').textContent=e.message);
refresh().catch(e=>el('status').textContent=e.message);
setup().catch(e=>el('summary').textContent=e.message);
