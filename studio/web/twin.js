'use strict';
const $=id=>document.getElementById(id);
const form=$('scenario'),status=$('status');
const main={cp:['Viscosity (cP)',10],other_cp:['Second viscosity (cP)',120],rho:['Density (kg/m³)',998],temperature:['Temperature (°C)',25],
 stroke_mm:['Release stroke (mm)',12],seconds:['Duration (s)',12],fs:['Sample rate (Hz)',100],seed:['Noise and timing seed',2718]};
const advanced={mass_g:['Moving mass (g)',51.5],radius_mm:['Sphere radius (mm)',9],k:['Stiffness (N/m)',13],
 vessel_mm:['Vessel diameter (mm)',80],fill_mm:['Fill depth (mm)',110],depth_mm:['Sphere centre depth (mm)',50],
 clearance_mm:['Mechanical travel limit (mm)',35],rod_mm:['Wetted rod (mm)',35],rod_radius_mm:['Rod radius (mm)',.35],
 magnet_radius_mm:['Magnet radius (mm)',2],
 dry:['Dry damping (N·s/m)',.012],friction:['Dry friction (N)',0],cubic:['Cubic stiffness (N/m³)',0],history:['History multiplier',1],
 added:['Added-mass multiplier',1],wall:['Wall correction multiplier',1],noise:['Noise SD (normalized)',0],
 offset:['Common offset (normalized)',0],spikes:['Spike fraction',0],gaps:['Missing fraction',0]};
const pose=placementForm($('placement'),true);
const magnetic=magneticPanel();
const geometry=['mass_g','radius_mm','k','vessel_mm','fill_mm','depth_mm','clearance_mm','rod_mm','rod_radius_mm','magnet_radius_mm'];
for(const [group,container] of [[main,'mainFields'],[advanced,'advancedFields']]){
 for(const [name,[label,value]] of Object.entries(group)){
  const l=document.createElement('label'),input=document.createElement('input');
  l.textContent=label;input.type='number';input.step='any';input.name=name;input.required=true;input.value=value;
  l.append(input);$(container).append(l);
 }
}
let result, job, playing=false, frame=0, playStart=0, startFrame=0, scheduled=0, drag;
const camera={mode:'2d',azimuth:.65,elevation:.24,zoom:1};
const colors=['#08726e','#a34828','#444bb0','#826122','#54787b','#6a4f99'];
// Default to the 2D section even when the browser supplies no WebGL context.
// The optional camera projects the same world geometry entirely on the CPU.
if(navigator.deviceMemory&&navigator.deviceMemory<=4)$('limited').checked=true;
function fields(){
 const data=Object.fromEntries(new FormData(form));
 for(const k of Object.keys({...main,...advanced}))if(k in data)data[k]=Number(data[k]);
 for(const k of pose.names)if(k in data&&form.elements[k].type==='number')data[k]=Number(data[k]);
 for(const k of ['water','memory_limited'])data[k]=form.elements[k].checked;
 data.magnetic=magnetic.read();
 return data;
}
async function api(path,body){
 const res=await fetch('/api/twin'+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 const data=await res.json();
 if(!res.ok)throw Error(data.detail||'Simulation request failed.');
 return data;
}
const setups=new Map();
const illustrative={};
let activeSetup='',planning=false;
function jitterLimit(){
 const fs=form.elements.fs.valueAsNumber;
 const valid=Number.isInteger(fs)&&fs>=25&&fs<=200;
 const max=valid?Math.ceil(500000/fs)-1:19999;
 $('mag-jitter_us').max=max;
 $('jitterLimit').textContent=valid?'At '+fs+' Hz, enter 0 to '+max+' µs, below half a sample interval.':
  'Set a whole sample rate from 25 to 200 Hz.';
}
form.elements.fs.addEventListener('input',jitterLimit);
function settings(){
 enableMatch();
 jitterLimit();
 const selected=$('setup').value;
 const g=setups.get(selected),measured=Boolean(g?.sensor_mount);
 if(selected!==activeSetup){
  for(const name of [...geometry,...pose.names]){
   const input=form.elements[name];
   if(!activeSetup)illustrative[name]=input.value;
   if(!selected)input.value=illustrative[name];
   else if(name in g)input.value=g[name]??'';
   else input.value=({sensor_mount:'side',sensor_mm:45,sensor_z_mm:4,magnet_offset_mm:0,
                      magnet_axis:'up',sensor_axis:'up',angle:0})[name]??'';
   if(geometry.includes(name))input.disabled=Boolean(selected);
  }
  activeSetup=selected;
 }
 pose.sync(measured);
 const mount=form.elements.sensor_mount;
 mount.disabled=!!selected;
 $('mountSummary').textContent=measured?
  (g.sensor_mount==='bottom'?'Below beaker':'Side mount')+' · measured · '+g.equilibrium_distance_mm.toFixed(2)+' mm at rest':
  (selected?'Legacy rig · illustrative side placement. Enter a radial distance outside the vessel.':
   'Illustrative values · '+(mount.value==='bottom'?'below beaker':'side mount')+' · positive down');
 const water=form.elements.water.checked;
 for(const key of ['cp','rho']){
  const input=form.elements[key];
  if(water&&!input.disabled){input.dataset.manual=input.value;input.value='';input.placeholder='From temperature'}
  if(!water&&input.disabled)input.value=input.dataset.manual;
  input.disabled=water;
 }
 form.elements.other_cp.disabled=form.elements.compare.value!=='fluid';
 const limited=$('limited').checked;
 if(limited)mode('2d');
 $('orbit').disabled=limited||Boolean(result?.config.memory_limited);
 const lateral=$('mag-lateral_x_mm').valueAsNumber!==0||$('mag-lateral_y_mm').valueAsNumber!==0;
 const rotating=$('mag-orientation_peak_deg').valueAsNumber!==0;
 const conversions=$('mag-conversion_hz').valueAsNumber>0;
 $('plan').disabled=limited||planning||lateral||rotating||conversions;
 $('planHelp').textContent=conversions?'The bank assumes regular observations. Set conversion rate to zero for nominal stroke comparisons.':
  rotating?'Set the rotation peak and both lateral peaks to zero to compare axial bank profiles.':
  lateral?'Set both lateral peaks to zero to compare axial bank profiles.':
  limited?'Turn off low-memory mode to use the archived bank.':'A unit log-viscosity prior and virtual profile scatter determine the projected SD reduction. Check both holds before a real release.';
 if($('mag-hand_peak_mm').valueAsNumber!==0)$('planHelp').textContent+=' Stroke comparisons exclude the simulated hand movement.';
 if($('mag-jitter_us').valueAsNumber>0)$('planHelp').textContent+=' Stroke comparisons use nominal sample times.';
 if($('mag-release_early_ms').valueAsNumber>0||$('mag-release_late_ms').valueAsNumber>0){
  $('planHelp').textContent+=' The bank assumes release at zero.';
 }
}
const optionsReady=api('/options').then(d=>{
 for(const r of d.setups){
  setups.set(r.id,r.geometry);
  $('setup').add(new Option(r.name+' · measured',r.id));
 }
 for(const r of d.recordings)$('recording').add(new Option(r.label,r.id));
}).catch(e=>status.textContent=e.message);
function enableMatch(){
 const id=$('recording').value;
 $('matchSettings').disabled=!id||!$('recording').selectedOptions[0]||$('recording').selectedOptions[0].textContent.endsWith(' · archived water');
}
$('recording').addEventListener('change',()=>{$('settingsNote').textContent='';enableMatch()});
$('matchSettings').onclick=async()=>{
 const id=$('recording').value;
 $('matchSettings').disabled=true;
 try{
  const saved=await api('/recording-settings',{recording:id});
  if(id!==$('recording').value)return;
  if(saved.setup&&!setups.has(saved.setup))throw Error('Refresh to load the measured setup.');
  form.elements.water.checked=false;
  $('setup').value=saved.setup;settings();
  for(const [k,v] of Object.entries(saved))form.elements[k].value=v;
  if(form.elements.fs.valueAsNumber*saved.seconds>6000)form.elements.fs.value=100;
  settings();$('planResult').textContent='';
  $('settingsNote').textContent='Applied recorded settings. Check the pose and simulated viscosity, then run again. '+
   (saved.temperature==null?'Practice temperature remains illustrative. ':'')+
   ($('limited').checked?'Disable low-memory mode to include candidate search.':'');
  status.textContent='Run simulation to apply the saved settings.';
 }catch(e){if(id===$('recording').value)$('settingsNote').textContent=e.message}
 finally{enableMatch()}
};
form.addEventListener('change',()=>{
 settings();
 if(!planning)$('planResult').textContent='';
 if(result&&!job)status.textContent='Inputs changed. Run again to update the displayed result and downloads.';
});
function mode(value){
 camera.mode=value;
 $('section').setAttribute('aria-pressed',value==='2d');$('orbit').setAttribute('aria-pressed',value==='3d');
 $('viewHelp').textContent=value==='3d'?'Drag or use arrow keys to orbit. The camera projects a simulated axial release. Arrows indicate direction.':'Equilibrium and ± holds are marked on the ruler. Arrows indicate force direction.';
 draw();
}
$('section').onclick=()=>mode('2d');$('orbit').onclick=()=>mode('3d');
$('zoom').oninput=e=>{camera.zoom=Number(e.target.value);draw()};
$('view').onpointerdown=e=>{
 if(camera.mode!=='3d')return;
 drag=[e.clientX,e.clientY];e.target.setPointerCapture(e.pointerId);
};
$('view').onpointermove=e=>{
 if(!drag)return;
 camera.azimuth+=(e.clientX-drag[0])*.012;
 camera.elevation=Math.max(-1.15,Math.min(1.15,camera.elevation+(e.clientY-drag[1])*.012));
 drag=[e.clientX,e.clientY];draw();
};
$('view').onlostpointercapture=()=>drag=null;
$('view').onkeydown=e=>{
 if(camera.mode!=='3d'||!e.key.startsWith('Arrow'))return;
 e.preventDefault();
 camera.azimuth+=((e.key==='ArrowRight')-(e.key==='ArrowLeft'))*.11;
 camera.elevation=Math.max(-1.15,Math.min(1.15,camera.elevation+((e.key==='ArrowDown')-(e.key==='ArrowUp'))*.09));
 draw();
};
const metric={
 motion:[1,'Displacement (mm)'],velocity:[2,'Velocity (m/s)'],acceleration:[3,'Acceleration (m/s²)'],
 energy:[4,'Mechanical energy (J)'],regime:[11,'Re'],kc:[12,'KC'],wo:[13,'Womersley'],force:[5,'Force (N)'],field:[14,'Normalized field'],recorded:[1,'Recorded field']};
function draw(){
 if(!result)return;
 const r=result.series[frame],c=result.config;
 $('time').value=frame;
 $('current').textContent=r[0].toFixed(3)+' s · '+r[1].toFixed(3)+' mm · '+r[2].toPrecision(4)+' m/s';
 apparatus($('view'),c,r,camera,result.magnetic,result.columns);
 if(!$('matchControls').hidden)drawMatch(r[0]);
 const choice=$('metric').value;
 const traces=[];
 let replayAxis=false;
 const add=(rows,column,label,color,dash=false,valid=null)=>traces.push({label,color,dash,points:rows.map(p=>[p[0],valid===null||p[valid]?p[column]:null])});
 let xlabel='Time (s)',cursor=r[0],description=metric[choice]?.[1]||'Mean squared mismatch';
 if(choice==='stroke'||choice==='absolute'||choice==='clipped'){
  const stroke=choice==='stroke',rows=stroke?result.field_profile:result.series;
  const clipped=choice==='clipped';
  if(stroke){xlabel='Signed travel (mm, positive down)';cursor=r[1]}
  description=rows.length?'Nominal XYZ · '+result.magnetic.units+' · before sensor limits':
    'No usable release contrast. Enter a moment to see the predicted field in µT.';
  if(clipped)description='Synthetic clipped sensor XYZ · µT · gaps left blank'+
   (result.magnetic.drift?' · includes drift':'');
  const first=clipped?result.columns.indexOf('Bx_clipped_uT'):stroke?1:18;
  ['X','Y','Z'].forEach((n,i)=>add(rows,first+i,n,colors[i]));
  if(clipped||result.magnetic.range_state==='exceeded'){
   for(const sign of [-1,1]){
    const bound=sign*c.magnetic.limit_ut;
    add([[rows[0][0],bound],[rows[rows.length-1][0],bound]],1,(sign>0?'+':'−')+' limit','#aa521e',true);
   }
  }
 } else if(choice==='drift'){
  const d=result.magnetic.drift;
  description='Synthetic sensor drift · '+d.units+' · additive change since the first sample, including gaps';
  const first=result.columns.indexOf(d.units==='µT'?'Bx_drift_uT':'Bx_drift_normalized');
  ['X','Y','Z'].forEach((n,i)=>add(result.series,first+i,n,colors[i]));
 } else if(choice==='loss'){
  if(result.losses){
   add(result.losses.mu.map((x,i)=>[x,result.losses.loss[i]]),1,'Closest retained profile per viscosity',colors[0]);
   const l=result.losses;
   description+=' · '+l.basis+' · '+(l.mismatch?'waveform mismatch · ':'')+(l.boundary?'grid boundary · ':'')+l.bands.map(b=>b.map(v=>v.toPrecision(3)).join('–')).join(' / ')+' cP';
  } else description=result.bank_note;
  xlabel='Viscosity (cP, log scale)';cursor=null;
 } else if(choice==='force'){
  ['Spring','Steady drag','Dry loss','History'].forEach((n,i)=>add(result.series,5+i,n,colors[i]));
 } else if(choice==='moving'){
  const name=result.magnetic.orientation?'orientation':'lateral';
  const valid=result.columns.indexOf(name+'_sensor_valid');
  if(valid>=0){
   for(const [i,axis] of ['x','y','z'].entries()){
    add(result.series,result.columns.indexOf(name+'_B'+axis+'_normalized'),axis.toUpperCase(),colors[i],false,valid);
   }
  }
  description='Normalized simulated field · '+(result.magnetic.orientation?'rotating magnet':'lateral motion');
 } else if(choice==='field'||choice==='recorded'){
  const rec=result.recording;
  const labels=['X','Y','Z'];
  if(choice==='field')labels.forEach((n,i)=>add(result.series,14+i,'Simulated '+n,colors[i],false,17));
  if(choice==='field'&&result.magnetic.drift)description+=' · includes synthetic sensor drift';
  if(rec){
   replayAxis=choice==='field'&&Boolean(rec.reason);
   labels.forEach((n,i)=>add(rec.rows,i+1,'Replay '+n,colors[i+3],true,4));
   description+=' · '+rec.source+' · '+rec.alignment+(rec.reason?' · '+rec.reason:' · normalized by each release reference');
   if(replayAxis)description+=' · Left axis simulated, right axis recorded counts';
   if(rec.quality&&!rec.reason)description+=' · '+rec.quality;
  } else if(choice==='recorded')description='Choose a recording and run the scenario.';

 } else {
  const [i,label]=metric[choice];
  add(result.series,i,label+' · base',colors[0]);
  if(result.compare)add(result.compare,i,label+' · comparison',colors[1],true);
  if(choice==='motion'){
   add(result.sensitivity,1,'Viscosity −10%',colors[2],true);add(result.sensitivity,2,'Viscosity +10%',colors[4],true);
  }
 }
 const bounds=choice==='stroke'?[-c.stroke_mm,c.stroke_mm]:choice==='loss'?null:[0,c.seconds];
 responsePlot($('plot'),traces,cursor,xlabel,bounds,choice==='loss',replayAxis);
 if((result.magnetic.lateral||result.magnetic.orientation)&&['field','recorded','absolute','clipped','stroke'].includes(choice)){
  description='Axial reference · '+description;
 }
 if(result.magnetic.jitter)description='Nominal timing · '+description;
 if(result.magnetic.conversions&&choice!=='loss')description='Before conversion losses · '+description;
 if(result.magnetic.release)description='Simulated release at 0 s · '+description;
 $('legend').replaceChildren(document.createTextNode(description||''));
 for(const trace of traces){
  const s=document.createElement('span');s.style.color=trace.color;s.textContent='  • '+trace.label;$('legend').append(s);
 }
}
function stop(){playing=false;cancelAnimationFrame(scheduled);$('play').textContent='Play'}
function animate(now){
 if(!playing)return;
 frame=Math.min(result.series.length-1,startFrame+Math.floor(Math.max(0,now-playStart)*result.config.fs*Number($('speed').value)/1000));
 draw();if(frame===result.series.length-1)stop();else scheduled=requestAnimationFrame(animate);
}
$('play').onclick=()=>{
 if(playing){stop();return}
 if(frame===result.series.length-1)frame=0;
 startFrame=frame;playStart=performance.now();playing=true;$('play').textContent='Pause';scheduled=requestAnimationFrame(animate);
};
$('speed').onchange=()=>{startFrame=frame;playStart=performance.now()};
$('reset').onclick=()=>{stop();frame=0;draw()};
$('time').oninput=e=>{stop();frame=Number(e.target.value);draw()};
$('metric').onchange=draw;
$('plotStroke').onclick=()=>{$('metric').value='stroke';draw()};
let matchLines;
function renderMatches(search){
 const area=$('simulationMatches'),link=$('matchesCsv'),source=$('matchSource');
 matchLines=null;
 area.hidden=!search;
 link.hidden=true;link.removeAttribute('href');
 $('matchControls').hidden=true;
 source.replaceChildren();
 if(!search)return;
 const notes=[];
 for(const [name,title] of [['local','Selected apparatus'],['bank','Archived profiles']]){
  const group=search[name];
  if(group?.status==='compared')source.add(new Option(title,name));
  else if(group?.reason)notes.push(title+' · '+group.reason);
 }
 $('matchNote').textContent=search.reason||((search.source==='demo'?'Practice trial. ':'')+search.limitation);
 $('matchScope').textContent=notes.join(' ');
 if(!source.options.length)return;
 link.href='/api/twin/'+job+'/export/matches';link.hidden=false;
 $('matchControls').hidden=false;
 chooseMatches();
}
function chooseMatches(){
 const group=result.search[$('matchSource').value],rank=$('matchRank');
 rank.replaceChildren();
 group.matches.forEach((m,i)=>rank.add(new Option((i+1)+' · '+m.simulation_cP.toPrecision(4)+' cP · RMS '+m.rms_vector.toPrecision(3)+
  (m.profile!=null?' · profile '+m.profile:''),i)));
 prepareMatch();
}
function prepareMatch(){
 const group=result.search[$('matchSource').value],rank=Number($('matchRank').value);
 const m=group.matches[rank],support=group.support,axis=Number($('matchAxis').value);
 const grid=group.times_s,signal=group.traces[rank],a=[],b=[];
 const value=p=>axis===3?Math.hypot(...p):p[axis];
 let j=1,prev=false;
 const rows=result.waveform.rows;
 for(let i=0;i<rows.length;i++){
  const row=rows[i],t=row[2];
  if(t>support.duration_s+1e-12)break;
  const next=Boolean(row[6]&&rows[i+1][2]<=support.duration_s+1e-12);
  if(!prev&&a.length){a.push([t,null]);b.push([t,null])}
  if(prev||next){
   while(j<grid.length-1&&grid[j]<t)j++;
   const f=(t-grid[j-1])/(grid[j]-grid[j-1]);
   const model=signal[j-1].map((v,k)=>v+f*(signal[j][k]-v));
   const observed=row.slice(7,10);
   a.push([t,axis===4?Math.hypot(...model.map((v,k)=>observed[k]-v)):value(observed)]);
   b.push([t,value(model)]);
  }
  prev=next;
 }
 const stats=group.refined+' / '+group.candidates+' candidates checked in full · '+
  support.covered_s.toFixed(3)+' of '+support.duration_s.toFixed(3)+' s paired · XYZ RMS '+m.rms_vector.toPrecision(4);
 $('matchSupport').textContent=stats+(group.partial?' · Bank ends at 8 s. The rest of the release is excluded here.':'')+
  (m.edge?' · Edge of the tested inputs.':'');
 $('matchLegend').textContent=(axis===4?'Vector length of recorded minus simulated XYZ.':'Solid teal · recording. Dashed orange · simulation.')+
  ' Normalized by each rest-to-hold span. Gaps carry no weight. Use the playback slider to inspect time.';
 matchLines=[{points:a,color:'#08756b'}];
 if(axis!==4)matchLines.push({points:b,color:'#bb5709',dash:true});
 drawMatch(result.series[frame][0]);
}
function drawMatch(t){
 if(!matchLines)return;
 const end=result.search[$('matchSource').value].support.duration_s;
 responsePlot($('matchPlot'),matchLines,t<=end?t:null,'Time from cue (s)',[0,end]);
}
$('matchSource').onchange=chooseMatches;
$('matchRank').onchange=$('matchAxis').onchange=prepareMatch;
function renderWaveform(w){
 const area=$('waveformResult'),link=$('waveformCsv'),summary=$('waveformStatus'),details=$('waveformDetail');
 area.hidden=!w;
 link.hidden=true;link.removeAttribute('href');
 summary.textContent='';details.textContent='';
 if(!w)return;
 const practice=w.source==='demo';
 $('waveformTitle').textContent=(practice?'Demo practice':'Recorded waveform')+' vs base simulation';
 const coverage=w.coverage===undefined?'':w.paired+' of '+w.samples+' points paired · '+
  w.covered_s.toFixed(3)+' of '+w.duration_s.toFixed(3)+' s covered ('+(100*w.coverage).toFixed(1)+'%). ';
 if(w.status!=='compared'){
  summary.textContent='Comparison withheld. '+w.reason;
  details.textContent=coverage;
  return;
 }
 summary.textContent='XYZ difference (RMS) '+w.rms_vector.toPrecision(4)+' · '+
  ['X','Y','Z'].map((axis,i)=>axis+' '+w.rms_xyz[i].toPrecision(3)).join(' · ');
 details.textContent=coverage+'The recorded cue is aligned to simulated zero. Each trace uses its own rest-to-hold span. '+
  'The difference is weighted by time and skips gaps. '+(practice?'Demo data only. ':'')+
  'This comparison cannot establish viscosity or physical accuracy.';
 link.href='/api/twin/'+job+'/export/waveform';link.hidden=false;
}
function render(data){
 result=data;frame=0;stop();$('time').max=result.series.length-1;
 magnetic.render(data.magnetic);
 $('movingPlot').disabled=!(data.magnetic.lateral||data.magnetic.orientation);
 if($('movingPlot').disabled&&$('metric').value==='moving')$('metric').value='field';
 renderWaveform(data.waveform);
 renderMatches(data.search);
 for(const id of ['time','play','reset'])$(id).disabled=false;
 settings();draw();
 const s=data.stats, cv=data.convergence, e=$('diagnostics'), grid=document.createElement('div');
 grid.className='metric-row';
 const values=[data.config.origin,'Viscosity '+s.cp.toPrecision(4)+' cP','Peak Re '+s.peak_Re.toPrecision(4),
 'Density '+data.config.rho.toPrecision(5)+' kg/m³', 'Drag '+s.law,
 'Low-Re damping ratio '+s.zeta_low_Re.toPrecision(3),'Model frequency '+s.model_frequency_hz.toPrecision(3)+' Hz',
 'Peak step change '+(cv.max_dx_over_stroke*100).toPrecision(3)+'% of stroke',
 'Equilibrium extension '+s.static_extension_mm.toPrecision(3)+' mm',
 'Tail / stroke '+s.tail_fraction.toPrecision(3),'History terms '+cv.memory_terms,'Seed '+data.config.seed];
 if(data.config.measured_gap_mm)values.push('Measured gap '+data.config.measured_gap_mm+' mm');
 const c=data.config;
 values.push('Rest distance '+c.equilibrium_distance_mm.toFixed(2)+' mm',
             'Minimum clearance '+c.minimum_clearance_mm.toFixed(2)+' mm',
             'Reference mount · north '+c.magnet_axis+' · sensor +Z '+c.sensor_axis+' · '+c.angle+'°');
 const p=c.magnetic;
 if(p.magnet_tilt_deg||p.sensor_roll_deg||p.sensor_pitch_deg){
  values.push('Magnet tilt '+p.magnet_tilt_deg+'° · azimuth '+p.magnet_azimuth_deg+'°',
              'Sensor roll '+p.sensor_roll_deg+'° · pitch '+p.sensor_pitch_deg+'°');
 }
 if(data.compare_stats)values.push('Comparison '+data.compare_stats.cp+' cP · '+data.compare_stats.law+' · step change '+(100*data.compare_stats.max_dx_over_stroke).toPrecision(3)+'%');
 for(const value of values){const span=document.createElement('span');span.textContent=value;grid.append(span)}
 e.replaceChildren(grid);
 for(const text of data.warnings){const item=document.createElement('p');item.className='warning';item.textContent=text;e.append(item)}
 window.mountScientist(e.parentElement.parentElement,'twin',job,'#plot');
}
async function run(data){
 $('run').disabled=true;stop();$('progress').value=0;
 renderWaveform(null);renderMatches(null);
 const submitted=JSON.stringify(data);
 for(const id of ['csv','json'])$(id).hidden=true;
 try{
  status.textContent='Submitting scenario…';const start=await api('',data);
  job=start.id;$('cancel').disabled=false;
  for(;;){
   const state=await api('/'+job);status.textContent=state.message;$('progress').value=state.progress;
   if(state.status==='done'){render(await api('/'+job+'/result'));break}
   if(['error','cancelled'].includes(state.status))return;
   await new Promise(resolve=>setTimeout(resolve,180));
  }
  if(JSON.stringify(fields())!==submitted)status.textContent='Showing the submitted values. Run again to apply edits.';
  for(const id of ['csv','json']){$(id).href='/api/twin/'+job+'/export/'+id;$(id).hidden=false}
 }catch(e){status.textContent=e.message}
 finally{job=null;$('run').disabled=false;$('cancel').disabled=true}
}
form.onsubmit=e=>{e.preventDefault();run(fields())};
$('cancel').onclick=async()=>{if(job)try{$('cancel').disabled=true;await api('/'+job+'/cancel',{})}catch(e){status.textContent=e.message}};
$('restore').onchange=async e=>{
 try{
  const f=e.target.files[0];if(!f||f.size>50000)throw Error('Choose a scenario JSON file under 50 KB.');
  await optionsReady;
  const {config,version}=JSON.parse(await f.text());
  const legacy=['M4.1','M8.3A'].includes(version);
  const supported=['M8.3B','M8.6B-drift-1','M8.6B-clipping-1','M8.6B-lateral-1','M8.6B-orientation-1','M8.6B-hand-1','M8.6B-jitter-1','M8.6B-conversions-1','M8.6B-release-1'];
  if((!legacy&&!supported.includes(version))||!config)throw Error('Choose a supported VibraSense twin scenario JSON.');
  if(version==='M4.1')Object.assign(config,{sensor_mount:'side',magnet_offset_mm:0,magnet_axis:'up',sensor_axis:'up'});
  for(const key of ['setup','recording']){
   if(config[key]&&![...form.elements[key].options].some(o=>o.value===config[key]))throw Error('The saved '+key+' is unavailable in this profile.');
  }
  if(['M8.6B-jitter-1','M8.6B-conversions-1','M8.6B-release-1'].includes(version)&&(!Number.isInteger(config.seed)||config.seed<0||config.seed>4294967295)){
   throw Error('Check the saved timing seed. Use a whole number from 0 to 4294967295.');
  }
  magnetic.restore(legacy?{}:config.magnetic,version,config.fs);
  $('setup').value='';form.elements.water.checked=false;settings();
  for(const k of [...Object.keys(main),...Object.keys(advanced),...pose.names,'setup','law','compare','water','memory_limited','recording']){
   const v=config[k];if(v===undefined)continue;
   if(config.setup&&geometry.includes(k))continue;
   const el=form.elements[k];if(!el)continue;
   if(el.type==='checkbox')el.checked=v===true;else el.value=v;
  }
  settings();
  if(config.setup&&!setups.get(config.setup).sensor_mount){
   for(const k of pose.names)if(config[k]!=null)form.elements[k].value=config[k];
   form.elements.sensor_mount.value='side';settings();
  }
  $('planResult').textContent='';status.textContent='Scenario loaded. Run simulation to recompute its trajectory.';
 }catch(err){status.textContent=err.message}
};
$('plan').onclick=async()=>{
 const out=$('planResult');planning=true;$('plan').disabled=true;
 const input=fields();
 try{
  out.textContent='Reading virtual bank…';const r=await api('/plan',input);
  if(JSON.stringify(fields())!==JSON.stringify(input)){out.textContent='Inputs changed. Compare again.';return}
  out.textContent=(r.recommended?'Suggested stroke '+r.recommended.stroke_mm+' mm · ':'')+r.interpretation;
  for(const x of r.candidates){
   const row=document.createElement('div');
   row.textContent=x.stroke_mm+' mm · '+(r.recommended
    ? x.profile_ids.length+' profiles · '+x.information_gain_nats.toPrecision(3)+' nats · '+(100*x.expected_log_sd_reduction).toFixed(1)+'% lower log-viscosity SD'
    : x.reason);
   out.append(row);
  }
  for(const x of r.skipped){
   const row=document.createElement('div');
   row.textContent=x.stroke_mm+' mm withheld · '+x.reason;
   out.append(row);
  }
 }catch(e){out.textContent=e.message}
 finally{planning=false;settings()}
};
settings();
run(fields());
