import {createLab} from './lab.js'
import {createExhibition} from './exhibition.js'
import {dampingPanel,fluidPanel,trialPanel} from './damping.js'
import {createGuide} from './guided.js'
const $=(s,r=document)=>r.querySelector(s);
const $$=(s,r=document)=>[...r.querySelectorAll(s)];
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=(v,d=2)=>v===null||v===undefined||!Number.isFinite(+v)?'—':Number(v).toLocaleString('en-US',{maximumFractionDigits:d,minimumFractionDigits:0});
const cp=(v)=>v===null||v===undefined?'—':Number(v).toLocaleString('en-US',{maximumSignificantDigits:4});
const unit=(v,u,d=2)=>v===null||v===undefined?'—':`${num(v,d)} ${u}`;
const S={page:'home',status:null,ports:[],profiles:[],datasets:[],experiments:[],models:[],apparatus:[],kind:'unknown',experimentId:null,wizardStep:0,
  exp:null,sensorSamples:[],selectedProfile:'historic-v6',sensorSnap:null,rulerLast:null,datasetPreview:null,librarySearch:'',libraryCategory:'all',
  simulation:null,simulationFrame:0,simulationRun:false,simulationSettings:{k:7,mass_kg:.085,radius_mm:15,density:1000,mu_cp:10,amplitude_mm:35,seconds:12,dry_c:.005,friction_n:.0002,drag_multiplier:1,added_mass:.5,cubic_eta:0},
  experimentFocus:null,trialFocus:null,virtualJob:null,virtualResult:null,glossaryShown:false};
const exhibition=createExhibition({S,api,esc,navigate,render,refreshData,toast})
const guide=createGuide({S,api,esc,num,cp,button,field,block,pageTitle,callout})
const lab=createLab({S,api,esc,navigate,render,refreshData,toast,readings,exhibition})
let draft=null
function keepForm(){
 if(!$('#sample-name'))return
 draft={kind:S.kind,values:$$('#view input[id],#view select[id],#view textarea[id]').map(el=>[el.id,el.value])}
}
function restoreForm(){
 if(!draft||!$('#sample-name'))return
 if(draft.kind===S.kind)for(const [id,value] of draft.values){
   const el=document.getElementById(id)
   if(el&&el.type!=='hidden'&&el.type!=='checkbox'&&el.type!=='radio'&&el.type!=='file')el.value=value
 }
 draft=null
}
document.querySelector('#view-mode').addEventListener('click',e=>{
 if(!e.target.closest('[data-mode-choice]'))return
 if(S.status?.busy||guideActions)return
 keepForm()
 render()
})
let lastTrialSeen=null,toastTimer=0,renderBusy=false,renderPending=false,observedAt=0;
async function api(path,method='GET',body,statusTimeout=2200,signal){const response=await fetch('/api'+path,{method,signal:path==='/status'?AbortSignal.timeout(statusTimeout):signal,headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined});
 const txt=await response.text();let obj;try{obj=JSON.parse(txt)}catch{obj={detail:txt}};
 if(!response.ok)throw Error(typeof obj.detail==='string'?obj.detail:JSON.stringify(obj.detail??obj));return obj;}
function toast(msg,type=''){const t=$('#toast');t.textContent=msg;t.className='toast visible '+type;clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.className='toast',4800)}
async function run(fn){try{return await fn()}catch(err){console.error(err);toast(err.message||String(err),'error');return null}}
function callout(title,description,type=''){return `<div class="callout ${type}"><span class="callout-icon">${type==='danger'?'!':type==='warn'?'!':'i'}</span><div><strong>${esc(title)}</strong><p>${esc(description)}</p></div></div>`}
function chip(label,type='outline'){return `<span class="chip ${type}">${esc(label)}</span>`}
function button(label,action,variant='primary',extra=''){return `<button class="btn btn-${variant}" data-act="${action}" ${extra}>${label}</button>`}
function field(label,id,type='text',val='',help='',attr=''){return `<div class="form-field"><label for="${id}">${label}</label><input type="${type}" id="${id}" value="${esc(val)}" ${attr}/>${help?`<div class="helptext">${help}</div>`:''}</div>`}
function info(text){return `<details class="details"><summary>Why does this matter?</summary><div class="details-body">${text}</div></details>`}
function pageTitle(eyebrow,title,desc,actions=''){return `<div class="page-intro"><div><div class="eyebrow">${eyebrow}</div><h1>${title}</h1><p>${desc}</p></div>${actions?`<div class="intro-acts">${actions}</div>`:''}</div>`}
function block(title,sub,body,extra=''){return `<section class="card ${extra}"><div class="card-head"><div><h3>${title}</h3>${sub?`<p>${sub}</p>`:''}</div></div>${body}</section>`}
function valueCard(label,value,note,tag=''){return `<div class="card kpi-card"><div class="row-between"><div class="metric-label">${label}</div>${tag}</div><div class="card-value">${value}</div><div class="metric-secondary">${note}</div></div>`}
function statusAge(st){
 return st?.status_age_s==null?Infinity:st.status_age_s+(performance.now()-observedAt)/1000;
}
function connectionState(st){
 if(!st?.connected)return 'disconnected';
 if(st.busy||st.connection_state==='busy')return 'busy';
 if(st.connection_state==='recovering'&&observedAt!==-Infinity)return 'recovering';
 return st.status_stale||statusAge(st)>2?'stale':'connected';
}
function statusText(st){
 const link=connectionState(st);
 if(link==='disconnected')return 'Disconnected';
 if(link==='recovering')return 'Recovering';
 if(link==='stale')return 'Stale status';
 if(link==='busy')return st.pc_release?(st.raw?.state==='LIVE'?'Recording':'Saving'):'Busy';
 return st.demo?'Demo device':'ESP32 · VS'+st.identity.firmware;
}
function readings(){
 const st=S.status,d=st?.device,link=connectionState(st),age=statusAge(st);
 const fresh=link==='connected';
 const ok=fresh&&d?.sensor_ok&&d.valid===1&&d.xyz?.length===3&&d.xyz.every(Number.isFinite);
 const temp=fresh&&!d?.temp_pending&&Number.isFinite(d?.temp)&&d.temp>=-55&&d.temp<=125&&Math.abs(d.temp-85)>.001?d.temp:null;
 const fault=({bus_error:'Magnetometer read error. Check the I²C connection.',not_ready:'Waiting for a fresh magnetic sample.',
    overflow_or_rail:'Sensor rejection, overflow or digital rail. Inspect the raw status.',sensor_fault:'Magnetometer unavailable. Check wiring and power.'})[st?.sensor_state];
 const message=link==='disconnected'?(st?.connection_message||'Connect a board or try Demo to practice.'):
    st?.connection_message|| (link==='busy'?(st.pc_release?
      (st.raw?.state==='LIVE'?'Continuous XYZ · follow the cues below':'Saving your recording · keep USB connected'):
      st.raw?.active?'Saving raw samples':
      ['LIVE','STOPPED'].includes(st.raw?.state)?'Raw transfer pending · open Sensors & distance':'Recording in progress · live preview paused'):
    !fresh?'Stale readings · waiting for a fresh status. Keep the board powered.':
    !ok?fault||'Sensor unavailable · check wiring and gap':
    'XYZ ready · '+num(age,1)+' s ago');
 return {ok,temp,age,device:ok?d:{},message,link};
}
function updateChrome(){
 const st=S.status,r=readings();
 const live=$('#top-live');
 live.className='top-live '+(st?.demo?'demo':r.ok?'connected':'');
 live.innerHTML='<span class="ping"></span>'+esc(statusText(st));
 for(const target of $$('[data-link-state]'))target.textContent=statusText(st);
 $('#device-button').textContent=st?.connected?'Manage device':'Connect ESP32';
 const rb=$('#main-status');
 rb.className='offline-ribbon '+(!st?.connected?'':!r.ok&&!st.busy?'stale':st.demo?'demo-ribbon':'live-ribbon');
 rb.innerHTML=`<strong>${st?.demo?'DEMO · synthetic readings only':r.link==='connected'?'ESP32 linked':esc(statusText(st))}</strong>
 <span>${esc(r.message)}</span><span>Temperature ${st?.pc_release?'checked before and after capture':r.temp===null?'unavailable':unit(r.temp,'°C',2)}</span>`;
 $$('.nav-link').forEach(b=>{
  const active=b.dataset.page===lab.section(S.page);
  b.classList.toggle('active',active);
  if(active)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');
 });
 $('#crumb-title').textContent=({home:'Laboratory',classic:'Overview',records:'Analysis & library',sample:'Test fluid',calibrate:'Calibration',handbook:'Help & equations',exhibition:exhibition.title(),test:'Test fluid',known:'Known-fluid calibration',sensor:'Sensors & distance',library:'Calibration library',simulation:'Simulation studio',history:'Experiments',advanced:'Settings & help',results:'Results & analysis',scientist:'AI scientist'})[S.page]||S.page;
}
function isGuide(){return S.page==='test'||S.page==='known'}
function navigate(page){
 if(page!=='simulation')S.simulationRun=false;
 const guided=page==='test'||page==='known';
 if((S.status?.busy||guideActions) && page!==S.page && !(page==='sensor'&&S.status?.raw?.active)){
   toast('Finish or stop the current release before leaving this screen.','warn');
   location.hash='#'+S.page;
   return;
 }
 if(guided && ((page==='known')!==(S.kind==='known'))){
   S.kind=page==='known'?'known':'unknown';
   S.experimentId=null;
   S.exp=null;
   S.wizardStep=0;
 }
 if(isGuide() && page!==S.page && S.wizardStep>1 && S.wizardStep<4){
   S.wizardStep=1;
   api('/reset-step','POST',{}).catch(err=>toast(err.message,'error'));
 }
 S.page=page;
 location.hash='#'+page;
 render();
 if(!S.status?.raw?.active&&(guided||['sensor','simulation'].includes(page))){
   api('/mode','POST',{mode:guided?S.kind:page}).catch(err=>toast(err.message,'error'));
 }
}
async function refreshData(){const results=await Promise.allSettled([api('/calibration/profiles'),api('/calibration/datasets'),api('/experiments'),api('/fluid-models'),api('/apparatus')]);
 const fields=['profiles','datasets','experiments','models','apparatus'];results.forEach((r,i)=>{if(r.status==='fulfilled')S[fields[i]]=r.value});}
let polling=false,guideEpoch=0,guideActions=0;
const needsStatus=new Set(['guided-start','smart-start','motion-start','set-equilibrium','save-negative','return-zero','save-stretch','start-capture','recover-capture','ruler-snapshot']);
const guideTransitions=new Set(['guided-start','guided-stretch','guided-release','motion-copy','smart-start','motion-start','hold-continuous','flow-create','flow-start','flow-repeat','raw-start','raw-stop','raw-resume','do-connect','do-disconnect','demo-connect','create-sample','back-step','set-equilibrium','save-negative','return-zero','save-stretch','start-capture','recover-capture','cancel-capture','next-release','new-session']);
async function settledRequest(path,data,button){
 const box=document.createElement('section'),msg=document.createElement('p'),bar=document.createElement('progress'),cancel=document.createElement('button');
 box.setAttribute('role','status');bar.max=1;bar.setAttribute('aria-label','Settling time');
 cancel.type='button';cancel.textContent='Cancel settling';cancel.disabled=true;
 cancel.onclick=()=>{cancel.disabled=true;run(()=>api('/settling/cancel','POST',{}))};
 S.holdError='';
 msg.textContent='Keep this position. Studio will save a fresh raw window if motion persists on a compatible board.';
 box.append(msg,bar,cancel);button.parentElement.before(box);
 let pending=false;
 const timer=setInterval(async()=>{
  if(pending)return;pending=true;
  try{const h=await api('/settling');if(h.active){msg.textContent=h.message;bar.value=h.fraction;cancel.disabled=false}}
  catch{cancel.disabled=true}finally{pending=false}
 },250);
 try{return await api(path,'POST',data)}
 catch(err){S.holdError=err.message||String(err);return null}
 finally{clearInterval(timer);box.remove()}
}
async function poll(){
 if(polling||guideActions)return;
 const epoch=guideEpoch;
 polling=true;
 try{
   const sent=performance.now();
   const st=await api('/status');
   if(epoch!==guideEpoch)return;
   const previous=S.status;
   S.status=st;
   observedAt=sent;
   if(st.connection_event==='board_restarted'&&(st.connection_event!==previous?.connection_event||
        st.identity?.boot_id!==previous?.identity?.boot_id)){
     S.sensorSnap=null;S.sensorSamples=[];
     toast('Board restarted. Check any saved buffer and repeat the references.','warn');
   }
   updateChrome();
   if(st.connected!==previous?.connected && (S.page==='home'||S.page==='sensor'||(isGuide()&&!S.experimentId)))await render();
   if(readings().ok){
     S.sensorSamples.push({t:Date.now(),xyz:st.device.xyz});
     if(S.sensorSamples.length>145)S.sensorSamples.shift();
   }else{S.sensorSamples=[];if(!st.connected)S.sensorSnap=null}
   updateLiveBits();
   if(isGuide()&&S.experimentId){
     if(S.awaitingCapture && st.current_experiment===S.experimentId && !st.busy && S.wizardStep===3){
       if(st.phase==='connected'&&st.last_trial&&st.last_trial!==lastTrialSeen){
         lastTrialSeen=st.last_trial;
         S.awaitingCapture=false;
         S.wizardStep=4;
         await refreshData();
         if(S.exp?.experiment?.metadata?.studio)await exhibition.open(S.experimentId)
         else await render();
         toast('Recording saved for review','success');
       }else if(st.phase==='capture_failed'){
         S.holdError=st.last_error;
         S.awaitingCapture=false;
         S.wizardStep=1;
         await render();
         toast(st.last_error,'error');
       }
     }
     if(!S.awaitingCapture && !st.busy && st.connected && st.next_reference==='EQ' &&
         previous?.next_reference!=='EQ' && S.wizardStep>1 && S.wizardStep<4){
       S.wizardStep=1;
       await render();
       toast('Reference lost. Check the sensor and restart from equilibrium.','warn');
     }
     if(previous?.connected && !st.connected){
       S.wizardStep=1;
       await render();
       toast(st.connection_message||st.last_error||'Disconnected. Reconnect to acquire fresh references.','warn');
     }
     if(!st.busy && st.can_recover!==previous?.can_recover)await render();
   }
 }catch(err){
   if(epoch!==guideEpoch)return;
   observedAt=-Infinity;S.sensorSamples=[];updateChrome();updateLiveBits();
   const indicator=$('#capture-state');
   if(indicator)indicator.textContent='Status delayed. Keep the board powered while Studio retries.';
 }finally{polling=false}
}
// Opt in for one guided run. Play the saved cue only on a new, fresh instruction.
let cuePlayer=null,cueStep=0,cueRepeat
function resetCues(){
 clearTimeout(cueRepeat)
 cuePlayer?.pause()
 cuePlayer=null
 cueStep=0
}
document.addEventListener('change',async e=>{
 if(e.target.id!=='guide-sound')return
 resetCues()
 const message=$('#sound-status')
 if(!e.target.checked){message.textContent='Sound cues off.';return}
 const test=cuePlayer=new Audio('/web/cue.wav')
 try{
   await test.play()
   if(cuePlayer===test)message.textContent='Test beep played. One beep to pull, two to release. Follow the screen.'
 }catch{
   if(cuePlayer===test){resetCues();e.target.checked=false;message.textContent='Playback blocked. Follow the live PC prompt.'}
 }
})
// STATUS for the idle sensor is suspended while the stream owns the serial link.
function packetAge(s){
 return (s.raw?.packet_age_s??Infinity)+(performance.now()-observedAt)/1000
}
function announceStep(){
 const s=S.status
 if(!cuePlayer||!s)return
 if(!s.pc_release){if(cueStep||!$('#guide-sound')?.checked)resetCues();return}
 const fresh=()=>S.status.pc_release&&!S.status.connection_message&&packetAge(S.status)<1.2&&
   document.visibilityState==='visible'&&S.status.raw?.state==='LIVE'&&
   (!S.status.raw.steps||(S.status.raw.steps.fresh&&S.status.raw.saved===S.status.raw.produced))
 if(!fresh())return
 const phase=s.capture_message?.startsWith('Pull down')?1:s.capture_message?.startsWith('Release now')?2:0
 if(phase<=cueStep)return
 cueStep=phase
 const sound=cuePlayer
 const play=()=>{
   if(cuePlayer!==sound||!fresh())return
   sound.currentTime=0
   sound.play().catch(()=>{})
 }
 play()
 if(phase===2)cueRepeat=setTimeout(()=>{if(S.status.capture_message?.startsWith('Release now'))play()},285)
}
function streamPreview(){
 return '<div id="stream-preview" hidden><strong id="stream-counts"></strong>'+
   '<canvas id="stream-xyz" style="width:100%;height:145px" role="img" aria-label="Magnetic counts over time in seconds"></canvas>'+
   '<p class="small">X (orange) · Y (green) · Z (blue) in counts · Time in seconds. Gaps indicate missing readings. Temperature checked after recording.</p></div>';
}
function updateStream(){
 const view=$('#stream-preview'),r=S.status?.raw;
 if(!view)return;
 view.hidden=!(r?.seen_rows && (S.status.pc_release||r.active));
 if(view.hidden)return;
 const info=$('#stream-counts');
 if(packetAge(S.status)>2||S.status.connection_message){
   info.textContent='Waiting for a status update. Keep USB connected. Last saved readings shown.';
 }else{
   const rate=r.stream_seconds>0?(r.seen_rows-1)/r.stream_seconds:null;
   info.textContent=num(r.saved,0)+' saved · '+num(r.stream_seconds,1)+' s this transfer · '+
     num(r.fresh_rows,0)+' of '+num(r.seen_rows,0)+' fresh · '+num(rate,1)+' reads/s'+
     (r.preview.at(-1)?.[1]==null?' · Waiting for fresh XYZ':'')+
     (r.host_timing?.gaps_over_500ms?' · PC delay '+num(r.host_timing.max_gap_s,2)+' s · Keep connected until saved':'');
 }
 drawPlot('stream-xyz',r.preview,['X','Y','Z'],['#bd681c','#008567','#346aaa']);
}
function updateLiveBits(){lab.live();if(S.status)lab.updateRecording(S.status,packetAge(S.status));refreshRawPanel();updateStream();announceStep();let live=readings(),s=live.device;for(let k of ['bx','by','bz']){let i=['bx','by','bz'].indexOf(k);const el=$(`[data-read="${k}"]`);if(el)el.textContent=num(s.xyz?.[i],0)}
 for(let [k,value] of [['temp',live.temp],['rate',live.ok?S.status?.poll_rate_hz:null],['field',s.xyz?Math.max(...s.xyz.map(Math.abs)):null]]){let el=$(`[data-read="${k}"]`);if(el)el.textContent=num(value,k==='rate'?1:k==='z'||k==='temp'?2:0)}
 const indicator=$('#capture-state');if(indicator&&S.status?.busy){
   indicator.textContent=S.status.connection_message||
     (S.status.pc_release&&S.status.raw?.state==='LIVE'&&S.status.raw?.seen_rows&&
       (packetAge(S.status)>1.2||(S.status.raw.steps&&(!S.status.raw.steps.fresh||S.status.raw.saved!==S.status.raw.produced)))?
       'Waiting for fresh readings. Do not release. Keep USB connected.':
       !S.status.pc_release&&S.status.phase==='capturing'&&live.age>2?'Waiting for fresh capture status. Keep the board powered.':
     S.status.capture_message||'Capturing on ESP32');
 }
 const prog=$('#capture-progress-fill');if(prog)prog.style.width=(S.status?.busy?S.status.capture_progress||0:0)+'%';
 if(S.page==='sensor'&&$('#sensor-plot')){
  const details={
   magnetic:live.ok?'Valid XYZ':'Unavailable',
   thermometer:live.temp===null?'Missing, pending or stale':'Reading received',
   lcd:live.link==='connected'&&S.status.device?.lcd_ok?'Detected':'Not confirmed',
   noise:live.ok&&S.status.sensor_noise_counts?S.status.sensor_noise_counts.map(v=>num(v,1)).join(' / '):'Need stable live readings',
   advisory:!live.ok?'No current sample':Math.max(...s.xyz.map(Math.abs))>=18000?'Strong signal · check linearity before using a model':'Below the historical model advisory'
  };
  for(const [key,text] of Object.entries(details))$('strong[data-sensor="'+key+'"]').textContent=text;
  updateRulerPreview(live.ok);
  if(!live.ok){for(const id of ['sensor-plot','position-plot']){const c=document.getElementById(id);c.getContext('2d').clearRect(0,0,c.width,c.height)}return}

  drawPlot('sensor-plot',S.sensorSamples.map(a=>[a.t/1000,...a.xyz]),['Bx','By','Bz'],['#d28a49','#08a991','#4889b3']);
 }
 }
function drawPlot(id,series,labels=['Signal'],colors=['#087e81'],options={}){
 const canvas=document.getElementById(id);if(!canvas||!series?.length)return;
 const r=canvas.getBoundingClientRect();let w=Math.max(300,r.width||650),h=Math.max(100,r.height||245),pixel=Math.min(window.devicePixelRatio||1,2);canvas.width=Math.round(w*pixel);canvas.height=Math.round(h*pixel);let g=canvas.getContext('2d');g.scale(pixel,pixel);
 g.clearRect(0,0,w,h);let px0=50,px1=w-14,py0=12,py1=h-29;let x=series.map(r=>r[0]);let y=series.flatMap(r=>r.slice(1).filter(v=>Number.isFinite(v)));
 if(!y.length)return;let xmin=Math.min(...x),xmax=Math.max(...x),ymin=Math.min(...y),ymax=Math.max(...y);let span=Math.max(1e-10,ymax-ymin);ymax+=span*.12;ymin-=span*.12;if(xmax===xmin)xmax+=1;
 const X=a=>px0+(a-xmin)/(xmax-xmin)*(px1-px0);const Y=a=>py1-(a-ymin)/(ymax-ymin)*(py1-py0);
 g.strokeStyle='#e1ebeb';g.lineWidth=1;g.font='11px Segoe UI, sans-serif';g.fillStyle='#81979d';
 for(let i=0;i<=4;i++){let yy=py0+(py1-py0)*i/4;g.beginPath();g.moveTo(px0,yy);g.lineTo(px1,yy);g.stroke();g.textAlign='right';g.fillText(num(ymax-(ymax-ymin)*i/4,(ymax-ymin)<0.001?6:(ymax-ymin)<.05?4:(ymax-ymin)<1?3:2),px0-7,yy+4)}
 for(let i=0;i<=4;i++){let xx=px0+(px1-px0)*i/4;g.textAlign='center';g.fillText(num(xmin+(xmax-xmin)*i/4-(xmin>1000000?xmin:0),1),xx,py1+17)}
 for(let col=1;col<series[0].length;col++){g.strokeStyle=colors[col-1]||'#3990a0';g.lineWidth=1.8;g.beginPath();let drawn=false;
  for(let row of series){if(!Number.isFinite(row[col])){drawn=false;continue}let xx=X(row[0]),yy=Y(row[col]);if(!drawn){g.moveTo(xx,yy);drawn=true}else g.lineTo(xx,yy)}g.stroke();}
}
async function render(){if(renderBusy){renderPending=true;return}renderBusy=true;try{updateChrome();let html='';
 switch(S.page){case'exhibition':html=await exhibition.page();break;case'classic':html=homePage();break;case'home':case'calibrate':case'sample':case'records':case'handbook':html=await lab.page();break;case'known':case'test':html=await measurePage();break;case'sensor':html=sensorPage();break;
 case'results':case'scientist':html=await analysisPage();break;case'library':html='<section class="card"><h2>Experimental liquid calibrations</h2><p>Manage named comparisons, revisions and provisional estimates.</p><a class="btn btn-primary" href="/web/bench.html?library=1">Open fluid library</a></section>'+libraryPage();break;case'simulation':html=lab.simNav()+simulationPage();break;case'history':html=await historyPage();break;case'advanced':html=advancedPage();break;default:html=homePage()}
 $('#view').className='view';$('#view').innerHTML=html;restoreForm();updateChrome();
 if($('#sample-method'))sampleRulerOptions();
 if($('#library-category'))$('#library-category').value=S.libraryCategory;
 $$('.guide-art').forEach(window.workspace.drawGuide);
 if(S.lastScreen!==S.page+S.wizardStep){window.scrollTo(0,0);$('#view').focus({preventScroll:true});S.lastScreen=S.page+S.wizardStep}
 requestAnimationFrame(()=>afterRender());}catch(err){$('#view').innerHTML=callout('Unable to load this screen',err.message+'. Check Studio and reopen this page.','danger')}finally{renderBusy=false;if(renderPending){renderPending=false;render()}}}
async function compareSavedTrial(box){
 const id=box.dataset.trial,eid=box.dataset.sample;
 const link='<a class="btn btn-outline" href="/web/bench.html?eid='+encodeURIComponent(eid)+'&trial='+encodeURIComponent(id)+'">Advanced Analysis, AI and exports</a>';
 async function show(confirmed){
   try{
     if(!confirmed)await api('/bench/action','POST',{action:'live',eid});
     const r=await api('/bench/result','POST',{key:id,same_sample:confirmed});
     const u=r.unified, fmt=(x,unit)=>Number.isFinite(x)?num(x,4)+' '+unit:'—';
     const label=u.reliability+(u.dynamic_cP!=null?' · '+fmt(u.dynamic_cP,'cP')+' · '+fmt(u.kinematic_cSt,'cSt'):'');
     const range=u.range_cP?(u.validated?'Indicative range ':'Simulation range ')+u.range_cP.map(v=>num(v,4)).join(' – ')+' cP. ':'';
     const detail=u.usable+' / '+u.attempts+' viscosity inputs · '+u.motion_usable+' resolved responses · '+fmt(u.temperature_C,'°C')+' · '+fmt(u.density_kg_m3,'kg/m³')+'. '+
       (u.batch?.median_cP?'Same-specimen median. ':u.validated?'Approved physical calibration. ':'Selected release. ')+range+u.warnings.join(' ')+' '+u.action;
     box.innerHTML=callout(label,detail,u.validated?'info':'warn')+trialPanel(u)+fluidPanel(u)+
       (!confirmed&&(u.attempts>=3||u.status==='confirm_sample')?'<button type="button" class="btn btn-primary" data-pool>Confirm same sample and combine releases</button> ':'')+link;
     if(u.damping)box.append(dampingPanel(u.damping));
     const btn=box.querySelector('[data-pool]');
     if(btn)btn.onclick=()=>{btn.disabled=true;show(true)};
   }catch(err){box.innerHTML='<p>'+esc(err.message)+'</p>'+link}
 }
 await show(false)
}
function afterRender(){updateLiveBits();guide.after();lab.after();
 const box=$('#provisional');if(box&&!S.status.busy){if(guide.on())guide.trial(box);else compareSavedTrial(box)}
if(S.page==='simulation'){if(!S.simulation)simulateRequest();else drawSimulation()}
 if(S.page==='test'||S.page==='known'){if(S.exp?.trials?.length){let t=S.exp.trials[S.exp.trials.length-1];if(t.analysis?.chart)drawPlot('trial-wave',t.analysis.chart,['Magnetic S(t)'],['#07817d'])}}if(S.page==='history'&&S.trialFocus?.analysis?.chart)drawPlot('history-wave',S.trialFocus.analysis.chart,['S(t)'],['#108d87'])}
function homePage(){
 if(guide.on())return guide.home()
 const connected=S.status?.connected,demo=S.status?.demo;
 const task=(title,text,action)=>`<div class="task-row"><div><strong>${title}</strong><p>${text}</p></div>${action}</div>`;
 return `<section class="hero"><div><div class="eyebrow">${demo?'PRACTICE SESSION':connected?'CONNECT & CHECK':'FIRST RELEASE'}</div>
 <h1>${demo?'Practice a fluid test':connected?'Check the instrument':'Start with the instrument'}</h1>
 <p>${demo?'Follow five guided releases with synthetic signals. Use any sample name and try 1,000 kg/m³ for the practice density.':connected?'Check sensor response and temperature before you move the spring. Verify the travel with a ruler.':'Connect your ESP32 over USB. To explore without equipment, choose Demo and follow the same five releases.'}</p>
 ${demo?button('Start a practice test →','go-test','light'):connected?button('Run instrument check →','run-self-test','light'):button('Connect & check →','open-connect','light')}</div>
 <canvas class="guide-art" data-phase="overview" data-mount="bottom" width="688" height="510" role="img" aria-label="Spring and magnet in fluid above the sensor"></canvas></section>
 <div class="grid two">
 ${block('Your first experiment','Use one setup and one fluid per sample.',
 task('1 · Verify the apparatus','Measure the spring, geometry and uncertainty.','<a href="/web/hub.html">Calibration hub →</a>')+
 task('2 · Check the sensor','Watch the axes and compare travel against a ruler.','<button class="btn btn-outline" data-page="sensor">Sensors</button>')+
 task('3 · Record known fluids','Use independent standards before estimating viscosity.','<button class="btn btn-outline" data-page="known">Calibrate</button>'))}
 ${block('Continue in Studio','Saved evidence stays on this computer.',
 task('Experiments',S.experiments.length?`${S.experiments.length} saved sessions. Resume from rest or review a report.`:'No samples saved yet. Each attempt is kept for review.','<button class="btn btn-outline" data-page="history">Open library</button>')+
 task('Explore a release','Compare models or ask the offline scientist to explain the evidence.','<button class="btn btn-outline" data-page="results">Results</button>')+
 (demo?task('Practice checks','Synthetic signals only.',button('Run self-test','run-self-test','outline')):task('Try the digital twin','Explore simulated motion in 2D or 3D.','<a href="/web/twin.html">Simulate →</a>')))}
 </div>`;
}
const experimentNames={unknown:'Test an unknown fluid',known:'Calibrate with known fluids',air:'Dry or control run',blind:'Blind validation'};
function modePicker(){
 return `<div class="form-field"><label for="sample-mode">Experiment type</label><select id="sample-mode">
 ${Object.entries(experimentNames).map(([id,label])=>`<option value="${id}" ${id===S.kind?'selected':''}>${label}</option>`).join('')}</select></div>`;
}
function motionSummary(sum){
 const records=sum.trials.filter(t=>t.analysis?.motion);
 if(!records.length)return '';
 const used=records.filter(t=>t.analysis.motion.usable).length;
 const returns=records.filter(t=>!t.analysis.motion.usable&&['near','over','strong','single'].includes(t.analysis.damping?.regime)).length;
 const detail=returns?' · '+returns+' additional return fits for review':'';
 return block('Continuous recordings · '+records.length+' saved',used+' passed the first motion check'+detail,
   '<p>Studio checks each recording again for a viscosity comparison. These results stay separate from physical calibration. Start each new attempt at rest.</p>'+
   '<div class="controls">'+button('Review all attempts','motion-review','primary','data-id="'+esc(sum.experiment.id)+'"')+
   '<a class="btn btn-outline" href="/web/bench.html?eid='+encodeURIComponent(sum.experiment.id)+'">Analyze experiment</a>'+
   button('Ask local AI','motion-ai','outline','data-id="'+esc(sum.experiment.id)+'"')+'</div>');
}
function motionEntry(status,e){
 if(!status?.connected||status.demo)return '';
 if(!status.identity?.capabilities?.includes('MOTION1'))
   return callout('Continuous capture needs updated firmware','The timed attempt needs MOTION1. Static references and any available manual recording remain unchanged.','warn');
 const locked=status.busy||status.can_recover||['LIVE','STOPPED'].includes(status.raw?.state)||['ARMED','RECORDING'].includes(status.device?.state);
 if(e.method!=='direct'||e.metadata?.enhanced)
   return block('Record without a static hold','Use a separate direct magnetic sample for automatic release detection.',
     '<p>Keep your fluid, apparatus and reference details. The original experiment stays saved. Return the ball to rest before starting.</p>'+
     button('Prepare timed test','motion-copy','primary',locked?'disabled':''));

 const smart=['HOLD2','RAW1','EVID1'].every(c=>status.identity.capabilities.includes(c));
 const distance=field('Measured mark below equilibrium (mm, optional)','motion-mm','number','','Enter only a distance you measured and can repeat. Leave blank for a shape comparison.','min="3" max="45" step="any"');
 return block('Moving equilibrium and initial stretch',smart?'Start at rest. Wait for the PC to ask you to pull. Keep holding until Release now appears.':'One 30-second recording covers rest, stretch and release.',
   distance+(smart?'<div class="controls">'+button('Start automatic hold and release','smart-start','primary',locked?'disabled':'')+'</div><p class="small">Recommended · a single recording checks rest, finds the hold and saves the decay. Watch the computer for Release now. If the ball slips early, keep clear and let Studio save the motion. The PC can extend a 20 s capture to 60 s for persistent motion.</p><details><summary>Alternative · timed recording</summary>':'')+
   '<p>Start with the ball hanging freely. Leave it free for 4 s. Follow the screen or LCD for the next 4 s, pause for 2 s, then release on cue and stay clear until saved (20–60 s). Pull down toward the sensor, pause near your mark and let go without pushing. Keep the ball clear of the bottom.</p>'+
   '<div class="controls">'+button('Record continuous attempt','motion-start','primary',locked?'disabled':'')+'</div>'+(smart?'</details>':'')+
   '<p class="small">The original XYZ readings and faults are saved. Estimated holds stay separate from verified calibration.</p>');
}
function motionRecording(status){
 return block(status.pc_release?'Continuous measurement':'Recording the full attempt',
   status.pc_release?'Follow the live instructions below. Release only on the PC cue. The LCD will not give this cue.':'Free movement 4 s · pull down 4 s · pause 2 s · release and keep clear 20 s',
   '<h2 id="capture-state" aria-live="assertive" role="status">'+esc(status.capture_message)+'</h2>'+
   '<div class="progress-track"><span id="capture-progress-fill"></span></div><div class="controls">'+
   button('Stop and keep data','cancel-capture','outline')+'</div>'+(status.pc_release?streamPreview():'')+'<p>Keep the ESP32 powered until the download finishes.</p>');
}
function motionMatches(v){
 if(!v)return '';
 return '<p>'+esc(v.note)+'</p>'+(v.coverage?'<p>'+esc(v.coverage.note)+'</p>':'')+(v.rows||[]).map(r=>'<p><strong>'+esc(r.bank)+'</strong> '+
   (r.rms==null?'':' · normalized RMS error '+num(r.rms,4)+' · ')+
   (r.nearest_cP==null?esc(r.note):'nearest simulation '+num(r.nearest_cP,3)+' cP · similar shapes '+r.span_cP.map(x=>num(x,3)).join('–')+
      ' cP'+(r.edge?' · grid edge':'')+(r.difference_from_reference_cP==null?'':' · difference from entered reference '+num(r.difference_from_reference_cP,3)+' cP'))+'</p>').join('');
}
function motionResult(trial,originalOnly=false){
 const m=trial.analysis.motion;
 const xyz=v=>v?.map(x=>num(x,1)).join(' / ')||'Unavailable';
 return block('Continuous attempt saved','Review the saved trials before repeating.',
   (originalOnly?'':'<div id="provisional" data-sample="'+esc(S.experimentId)+'" data-trial="'+esc(trial.id)+'">Checking saved motion…</div>')+
   '<details><summary>Original recording analysis</summary><p>'+esc(m.message)+'</p><p>Estimated rest XYZ · '+xyz(m.rest_xyz)+' counts<br>Estimated hold XYZ · '+xyz(m.hold_xyz)+
   ' counts<br>Observed departure · '+unit(m.release_s,'s',3)+(m.pc_hold?(m.cue_s==null?' · No PC cue':' · PC cue '+unit(m.cue_s,'s',3)):' · scheduled cue 10 s')+'</p>'+
   '<p>Measured mark '+(m.measured_mm==null?'unavailable':unit(m.measured_mm,'mm',2))+' · valid readings '+num(m.usable_ticks,0)+' / '+num(trial.features.timing?.ticks,0)+
   ' · frequency '+unit(trial.features.frequency_hz,'Hz',3)+' · magnetic decay '+unit(trial.features.magnetic_decay_index_per_s,'1/s',3)+' · probe '+unit(trial.temperature,'°C',2)+'</p>'+
   '</details>'+ (trial.analysis.chart?.length?'<div class="plot-box"><canvas id="trial-wave" class="plot"></canvas><div class="plot-caption">Normalized magnetic response · seconds after observed departure</div></div>':'')+
   (m.warnings||[]).map(s=>callout('Check this attempt',s,'warn')).join('')+motionMatches(m.virtual)+
   '<div class="controls">'+button('Record another attempt','next-release','primary','data-motion="1"')+
   button('Export experiment ZIP','export-current','outline')+
   button('Replay raw trace','replay-trial','outline','data-id="'+esc(trial.id)+'"')+
   '<a class="btn btn-outline" href="/api/trials/'+encodeURIComponent(trial.id)+'/raw">Raw CSV</a></div>');
}
async function motionReview(id,local,compact=false){
 modal('Continuous recordings','<div id="motion-report" role="status">Checking the saved recordings…</div>');
 const target=$('#motion-report');
 const response=await fetch('/api/motion-review',{method:'POST',headers:{'Content-Type':'application/json'},
   body:JSON.stringify({experiment_id:id,local_model:local,compact})});
 if(!response.ok){target.textContent=(await response.json()).detail||'Could not open recording.';return}
 const reader=response.body.pipeThrough(new TextDecoderStream()).getReader();
 let pending='';
 function renderCard(card){
   return '<h3>'+esc(card.title)+'</h3><p>'+esc(card.text)+'</p>'+card.facts.map(f=>'<div>'+
    esc(f.label)+' · <strong>'+esc(Array.isArray(f.value)?f.value.join(' – '):f.value)+' '+esc(f.unit)+'</strong></div>').join('');
 }
 try{
   while(target.isConnected){
     const {done,value}=await reader.read();
     if(done)break;
     const parts=(pending+value).split('\n');pending=parts.pop();
     for(const part of parts.filter(Boolean)){
       const d=JSON.parse(part);
       if(d.event==='report'){
         target.innerHTML='<div id="motion-answer">'+(local?'Waiting for local AI. You can already review the calculations.':'')+'</div>'+
          Object.values(d.cards).map(renderCard).join('')+'<h3>Individual attempts</h3>'+
          d.history.map(t=>'<details class="details"><summary>Attempt '+num(t.attempt,0)+' · '+(t.usable?'Estimate':'Review')+
           ' · '+unit(t.frequency,'Hz',3)+'</summary><div class="details-body"><p>'+esc(t.message)+'</p><p>Departure '+unit(t.release,'s',3)+
           ' · magnetic decay '+unit(t.decay,'1/s',3)+'</p><p>Rest XYZ '+esc(t.rest?.map(x=>num(x,1)).join(' / ')||'unavailable')+
           ' · hold XYZ '+esc(t.hold?.map(x=>num(x,1)).join(' / ')||'unavailable')+' counts · measured mark '+unit(t.mm,'mm',2)+'</p><p>'+esc((t.warnings||[]).join(' '))+'</p>'+motionMatches(t.virtual)+
           '<a href="/api/trials/'+encodeURIComponent(t.trial)+'/raw">Download raw CSV</a></div></details>').join('');
       }else if(d.event==='fallback'){
         const answer=target.querySelector('#motion-answer');
         answer.textContent=d.message;
         if(d.compact_retry)answer.insertAdjacentHTML('beforeend',button('Retry with compact local AI','motion-compact','outline','data-id="'+esc(id)+'"'));
       }
       else if(d.event==='selection')target.querySelector('#motion-answer').innerHTML='<strong>Highlighted by '+esc(d.model)+'</strong>'+
         Object.values(d.cards).map(renderCard).join('')+'<hr>';
     }
   }
 }catch(err){
   const answer=target.querySelector('#motion-answer');
   (answer||target).textContent='Review interrupted. Saved attempts are unchanged. Reopen the review to retry.';
 }finally{await reader.cancel()}
}
function captureOptions(){
 const caps=S.status?.identity?.capabilities||[];
 return `<div class="form-row" style="margin-top:14px">
 <div class="form-field"><label for="reference-mode">Static references</label>
 <select id="reference-mode"><option value="standard">Rest and positive hold</option>
 <option value="enhanced" ${caps.includes('NEG')?'':'disabled'}>Enhanced · −A, rest and +A</option></select>
 <div class="helptext">${caps.includes('NEG')?'Enhanced uses equal ruler displacements on opposite sides.':'Independent negative hold requires compatible firmware.'}</div></div>
 <div class="form-field"><label for="post-seconds">Time after release (timed motion always uses 20 s)</label><select id="post-seconds" ${caps.includes('POST')?'':'disabled'}>
 ${[20,15,10].map(n=>`<option value="${n}">${n} seconds</option>`).join('')}</select>
 <div class="helptext">${caps.includes('POST')?'With a PC cue, 20 s may extend to 60 s for persistent motion.':'Duration fixed by firmware. POST capability required.'} Fixed 100 Hz target. Review the achieved rate after transfer.</div></div></div>`;
}
function referenceStep(e){
 const next=S.status?.next_reference;
 if(next==='RETURN'){
   return block('Return to equilibrium','Bring the target back to rest. Let it settle before confirming zero again.',
     releaseDiagram('rest')+`<div class="controls">${button('Confirm return to zero','return-zero')}${button('Back to equilibrium','back-step','outline')}</div>`);
 }
 const negative=next==='NEG';
 const stroke=e.metadata.release_mm;
 const actual=S.status?.demo?stroke:'';
 const instruction=negative?'Enhanced mode · move UP from equilibrium. Enter the measured distance as a positive number. Keep holding until the return prompt.':
   'Move down to +A below rest. Keep the target steady until the release cue.';
 return `<div class="grid two" style="margin-top:18px">${block(negative?'Save the negative hold':'Save the positive hold',instruction,
   releaseDiagram(negative?'negative':'stretch')+
   field('Measured distance from rest (mm)','hold-stretch','number',actual,`Enter the positive magnitude. Planned distance ${num(stroke,2)} mm.`,'min="4" max="45" step="any"')+
   `<div class="controls">${button(negative?'Save −A reference':'Save initial stretch',negative?'save-negative':'save-stretch')}${button('Back to equilibrium','back-step','outline')}</div>`)}
 ${block('Check the full travel','Watch all three axes while moving slowly.',
   `<div class="line-stats">${['bx','by','bz'].map(k=>`<div class="mini-stat"><span>${k.toUpperCase()} counts</span><strong data-read="${k}">—</strong></div>`).join('')}</div>`+
   callout('Check clearance and immersion','Strong counts are recorded. Above the historical 18,000-count advisory, verify linearity before using calibrated results. Inspect overflow and clipping flags separately.','warn')+
   info('The two measured vectors at rest and at +A define the magnetic projection. Enhanced mode records a third, independent vector at −A.'))}</div>`;
}
function transferPanel(status){
 const recovery=status?.can_recover;
 const failures=S.exp?.incomplete_transfers||[];
 if(!recovery&&!failures.length&&!status?.last_error)return '';
 const message=status.last_error||failures.at(-1)?.reason||'The instrument holds a recording that has not been archived.';
 return `<section class="card" style="margin-top:15px">${callout('Check the saved buffer',message,'warn')}
 <div class="controls">${recovery?button('Recover last buffer','recover-capture'):''}
 ${button('Export received data','export-current','outline')}${button('Manage connection','open-connect','ghost')}</div></section>`;
}
function measureSteps(){return `<div class="steps">${['Sample','Equilibrium','Initial stretch','Release','Review'].map((q,i)=>`<div class="step ${S.wizardStep===i?'active':S.wizardStep>i?'done':''}"><span class="step-num">${S.wizardStep>i?'✓':i+1}</span><span class="step-title">${q}</span></div>`).join('')}</div>`}
function releaseDiagram(phase='rest'){
 const note={negative:'−A · move up from rest and hold still',rest:'0 mm · let the ball settle at rest',stretch:'+A · move down from rest and hold still',release:'Release from +A on cue, without pushing'}[phase];
 const rig=S.apparatus.find(a=>a.id===S.exp?.experiment.apparatus);
 const mount=rig?.placement?.sensor_mount||(rig?.id?.startsWith('rig-')?'unknown':'bottom');
 const offset=rig?.placement?150*rig.placement.sensor_mm/rig.vessel_mm:0;
 return `<figure class="guide-figure"><canvas class="guide-art" width="688" height="510" data-mount="${esc(mount)}" data-offset="${offset}" data-phase="${phase}" data-stroke="${esc(S.exp?.experiment.metadata.release_mm||12)}" role="img" aria-label="${note}"></canvas><figcaption>${note} · ${esc(mount)} mount schematic</figcaption></figure>`;
}
async function measurePage(){let known=S.kind==='known';
 if(S.status.busy&&S.status.pc_release&&S.status.raw?.steps&&S.status.current_experiment===S.experimentId&&
    S.exp?.experiment?.id===S.experimentId)return lab.recording(S.exp.experiment,streamPreview());
 if(S.experimentId){S.exp=await api('/experiments/'+S.experimentId).catch(()=>null)}let e=S.exp?.experiment;let sum=S.exp;
 if(e?.metadata?.studio && S.wizardStep){
   if(S.wizardStep===3 && S.status.busy)return S.status.pc_release&&S.status.raw?.steps?
     lab.recording(e,streamPreview()):motionRecording(S.status)
   if(S.wizardStep===4)return exhibition.reviewLink(e.id)
   return lab.prepare(e,sum)
 }
 if(guide.on()&&['known','unknown'].includes(S.kind)){
   if(!e||S.wizardStep===0)return guide.form(known)
   if(S.wizardStep===1&&guide.ready(e)&&!S.holdError)return guide.prepare(e,sum)
   if(S.wizardStep===3&&S.status.busy&&S.status.motion_active)return guide.header(known,1)+motionRecording(S.status)
   if(S.wizardStep===4){
     const trial=sum.trials.find(t=>t.id===S.status.last_trial)||sum.trials.at(-1)
     if(e.metadata?.exhibition && trial)return exhibition.reviewLink(e.id)+
       '<details class="details"><summary>Waveform and recording checks</summary>'+motionResult(trial,true)+'</details>'
     if(trial?.analysis?.motion)return guide.header(known,2)+
       '<div class="controls">'+button('Record next trial','next-release','primary','data-motion="1"')+button('Export experiment ZIP','export-current','outline')+'</div>'+
       '<div id="provisional" data-sample="'+esc(e.id)+'" data-trial="'+esc(trial.id)+'">Calculating from the recorded motion…</div>'+
       '<details class="details"><summary>Original waveform and recording checks</summary>'+motionResult(trial,true)+'</details>'
   }
 }
 const title=experimentNames[S.kind];
 const intro=({known:'Supply an independent reference viscosity at the measured temperature.',unknown:'Record comparable releases for one fluid and setup.',air:'Characterize baseline losses with the same assembly. Enter the independently determined density of the surrounding medium.',blind:'Use a coded sample. Keep its reference viscosity hidden from the model and training data.'})[S.kind];
 let common=pageTitle('GUIDED MEASUREMENT / '+(known?'CALIBRATION':'TEST'),title,intro,S.status?.busy||S.wizardStep===0?'':button('New sample','new-session','outline'));
 let status=S.status;
 if(!status?.connected)common+=callout('First connect your ESP32','Use the Connect ESP32 control above. You can practice the guided procedure in Demo mode, but demo samples cannot train a real viscosity model.','warn');
 common+=measureSteps();
 if(S.wizardStep===0||!e){return common+`<div class="grid two"><section class="card"><div class="card-head"><div><h2>01 / Tell us about your ${known?'reference fluid':'sample'}</h2><p>Only information needed for this experiment is shown.</p></div></div>
 ${modePicker()}<div class="form-row" style="margin-top:14px">${field('Sample name','sample-name','text',known?'Reference fluid':'Unknown sample','e.g. glycerin 40%')}${field('Fluid density (kg/m³)','sample-density','number','','Greater than zero and below 2500. Measure independently. Demo example 1000.','step="any" min="0"')}</div>
 <div class="form-row" style="margin-top:14px">${field('Density uncertainty (kg/m³)','density-uncertainty','number','','If known, enter a positive uncertainty below the density.','min="0" step="any"')}${field('Planned stroke (mm)','sample-stretch','number',12,'4–45 mm. Try 12 mm after checking clearance. Confirm actual travel on each hold.','min="4" max="45" step="any"')}</div>
 ${captureOptions()}
 <div class="form-row" style="margin-top:14px">${field('External thermometer (°C)','sample-temp','number','','Optional sample context. The probe may be unavailable.','step="any"')}</div>
 ${known?`<div class="form-row" style="margin-top:14px">${field('Reference dynamic viscosity (cP)','reference-cp','number','','At the measured temperature; use an independently known standard','min="0.01" step="any"')}${field('Reference source','reference-source','text','','Datasheet, calibrated viscometer or validated correlation')}</div>`:''}
 <div class="form-row advanced-only" id="analysis-settings" style="margin-top:14px"><div class="form-field"><label for="sample-method">Analysis method</label><select id="sample-method"><option value="direct" selected>Direct magnetic · recommended</option><option value="displacement">Calibrated position · advanced</option></select><div class="helptext">Direct magnetic requires no ruler map for damping features.</div></div><div class="form-field"><label for="sample-trials">Target good trials</label><select id="sample-trials"><option value="5" selected>5 releases (recommended)</option><option value="3">3 releases (pilot)</option><option value="7">7 releases (extended)</option></select></div></div>
 <div class="form-field"><label for="sample-apparatus">Measured apparatus</label><select id="sample-apparatus">${S.apparatus.map(a=>`<option value="${esc(a.id)}" ${a.id===(localStorage.getItem('vs_m3_setup')||'prototype-1')?'selected':''}>${esc(a.name)} · ${esc(a.placement?.sensor_mount||'unverified')}</option>`).join('')}</select><span class="small">For the built-in research estimate, select the measured 60 g setup only if it matches your bottom-mounted apparatus. Use an approved calibration for other rigs.</span><a href="/web/hub.html">Measure or review a setup</a></div>
 <div id="ruler-choice" hidden><div class="form-field"><label for="sample-ruler">Confirm this exact setup, background and approved training session</label>
 <select id="sample-ruler"></select><div class="helptext">Signed millimetres from equilibrium, positive down. Use buffered equilibrium steps. Each run checks sensor readback and reference positions. Choose Direct magnetic to measure damping and frequency without displacement.</div></div></div>
 <div class="form-field" style="margin-top:13px"><label for="sample-notes">Notes / special conditions</label><textarea id="sample-notes" placeholder="Magnet orientation, vessel, batch, release considerations (optional)"></textarea></div>
 ${status?.identity?.capabilities?.includes('MOTION1')?`<div class="flow-box"><strong>Automatic release detection · 30 seconds</strong>
 <p>Choose Direct magnetic and Rest and positive hold. Continue to equilibrium to start a timed attempt with a moving rest and an optional measured mark.</p></div>`:''}
 ${status?.raw&&!status.demo?`<div class="flow-box"><strong>Capture from settling through damping</strong><p>Start now and mark references while recording. Imperfect holds stay available for review. Follow the PC for the release cue.</p>
 ${button('Start guided recording','flow-create','primary',status.busy||status.can_recover||['LIVE','STOPPED'].includes(status.raw.state)?'disabled':'')}
 <p class="small">Maximum 300 s · 2 s before release · timed stop after your manual release mark using the time above. For custom limits use Sensors &amp; distance.</p></div>`:''}
 <div class="controls">${status?.connected?button(status.identity?.capabilities?.includes('MOTION1')?'Continue to automatic recording or static holds':status.raw?'Use buffered equilibrium steps':'Continue to equilibrium  →','create-sample',status.identity?.capabilities?.includes('MOTION1')||!status.raw?'primary':'outline'):button('Connect to begin','open-connect')+button('Continue to equilibrium','create-sample','outline','disabled')}<span class="muted small">A named session keeps all trials together.</span></div>
 </section><div>${status?.raw&&!status.demo?block('What happens next?','Guided continuous recording',`<ol class="quality-list"><li>Start recording before settling. Mark equilibrium when ready.</li><li>Check clearance and immersion. Measure the stretch and mark the held position.</li><li>Follow the PC cue or release manually. Mark release as you let go.</li><li>Stop and save, review the trace and correct any uncertain markers. Repeat with fresh holds.</li></ol><p class="small">The buffered steps remain available separately. Those steps take static references before starting capture.</p>`):block('What happens next?','Buffered recording',`<ol class="quality-list"><li>Measure the resting equilibrium with the target held still.</li><li>Check clearance and immersion. Measure the held offset with a ruler.</li><li>Start acquisition, release on the cue, and inspect the full waveform.</li><li>Repeat until the target number of trials passes quality checks.</li></ol>`)}
 ${callout('Physical validity matters',known?'Do not use simulation or archived water trials as new fluid standards. Only measured, comparable held-release trials can train the empirical calibration.':'If no independently validated known-fluid model exists, the app will show qualified magnetic features and virtual candidates—not an invented viscosity.')}
 ${info('Density is required to convert dynamic viscosity μ in cP into kinematic viscosity ν in cSt: ν = 1000 × μ / ρ when ρ is in kg/m³. Both quantities refer to the measured fluid temperature.')}</div></div>`}
 let target=e.target_trials,practice=e.metadata.condition?.source==='demo'||(!e.metadata.condition&&Boolean(status?.demo)),completed=practice?Math.min(sum.practice_completed,target):sum.accepted;
 if(S.wizardStep===1)common+=transferPanel(status);
 const rejected=sum.trials.filter(t=>!t.accepted&&!t.analysis?.practice_passed&&!t.analysis?.motion);
 if(S.wizardStep===3 && status.busy && status.motion_active)return common+motionRecording(status);
 if(S.wizardStep===1&&!S.holdError)common+=motionEntry(status,e);
 if((S.wizardStep===1||S.wizardStep===4)&&!status.busy)common+=motionSummary(sum);
 if(!sum.trials.length||!sum.trials.every(t=>t.analysis?.motion))common+=`<section class="card sample-strip"><div><h3>${esc(e.label)}</h3><p class="small muted">${num(e.density,2)} kg/m³ · ${esc(e.method==='direct'?'Direct magnetic':'Calibrated displacement')} · ${sum.attempts} attempts</p></div>
 <div><strong>${completed}/${target} ${practice?'practice releases · synthetic':'accepted physical releases'}</strong>
 <div class="trial-bar">${Array.from({length:target},(_,i)=>`<div class="trial-mark ${i<completed?'done':i===completed?'current':''}">${i<completed?'✓':i+1}</div>`).join('')}</div></div>
 ${rejected.length?`<details><summary>${rejected.length} excluded · retry from equilibrium</summary>${rejected.map(t=>`<p>Attempt ${sum.trials.indexOf(t)+1} · ${esc(t.reason)}</p>`).join('')}</details>`:''}</section>`;
 if(S.wizardStep>=1&&S.wizardStep<=3&&!status?.busy&&status?.connected){
   const modern=status.identity?.capabilities?.includes('HOLD2');
   if(S.holdError){
     const continuous=status.raw&&!status.demo&&e.method==='direct'&&!status.can_recover&&!['LIVE','STOPPED'].includes(status.raw.state);
     const timed=status.identity?.capabilities?.includes('MOTION1')&&!status.demo;
     common+=callout('Static reference paused','Return the ball to rest. '+(timed?
       modern&&status.identity.capabilities.includes('EVID1')&&status.identity.capabilities.includes('RAW1')?
       'Start automatic hold and release below. Wait for the pull instruction, then release only on the PC cue.':
       'Use the timed test below to record small swings and detect release automatically.':
       continuous?'Choose continuous recording below and mark the positions as you go.':'Check the device status before retrying.'),'warn')+
       '<details class="details"><summary>Why did the static reference pause?</summary><p>'+esc(S.holdError)+'</p></details>';
     if(timed)common+=motionEntry(status,e);

     if(continuous)common+=`<section class="card"><strong>Manual recording with markers</strong>
       <p>Restart at rest with this sample. Mark equilibrium and holds while recording. This saves raw evidence for review without adding a qualified release.</p>
       ${button('Switch to continuous recording','hold-continuous','outline')}</section>`;
   }
   if(!status.demo&&!status.pc_reference&&S.wizardStep<3)common+=`<p class="small">${modern?'HOLD2 · Studio verifies all 80 fresh readings.':'Older firmware · the board controls the stability limit. Use Setup & firmware to check for HOLD2.'} Ruler distance and signal stability are checked separately.</p>`;
   if(status.pc_reference)common+=callout('Raw hold saved on this PC',
     (status.next_reference==='ARM'?'Keep holding at your measured mark. Press Start and wait for Release now on this screen.':
      status.next_reference==='RETURN'?'Return to equilibrium before saving the next position.':'Move to the next mark and enter the measured distance. Keep holding during capture.')+
     ' This attempt will be saved for analysis only.','warn');
   else if(S.holdWarning)common+=callout('High reference noise','This release will be saved for diagnostics only. Repeat from equilibrium for a quieter measurement.','warn');
 }
 if(S.wizardStep===1){return common+`<div class="grid two" style="margin-top:18px">${block('02 / Static equilibrium','Let the target settle in the fluid, then capture the resting field.',`${releaseDiagram('rest')}
 <div class="controls">${button('Set equilibrium','set-equilibrium','primary',!status.connected||status.can_recover||status.busy?'disabled':'')}${button('Back','back-step','outline')}</div>
 ${callout('What if the ball is slightly moving?','Keep the position while saving. If a hold stays noisy, compatible boards collect a fresh raw window automatically. Raw holds stay separate from qualified calibration.','warn')}
 ${info('A stable equilibrium is needed because the magnetic sensor measures the magnet field, not an absolute physical coordinate. The software subtracts the measured resting field before analyzing the release. Buoyancy can move this equilibrium between liquids.')}`)}
 ${block('Live sensor check','Verify the QMC and temperature before capturing',`<div class="line-stats"><div class="mini-stat"><span>Bx raw</span><strong class="mono" data-read="bx">${num(readings().device.xyz?.[0],0)}</strong></div><div class="mini-stat"><span>By raw</span><strong class="mono" data-read="by">${num(readings().device.xyz?.[1],0)}</strong></div><div class="mini-stat"><span>Bz raw</span><strong class="mono" data-read="bz">${num(readings().device.xyz?.[2],0)}</strong></div></div>
 <div class="separator"></div><p class="small">Temperature: <strong data-read="temp">${num(readings().temp,2)}</strong> °C</p><p class="notice-inline">Actual sample rate is measured from the downloaded capture, not the browser polling rate.</p>`)} </div>`}
 if(S.wizardStep===2)return common+referenceStep(e);
 if(S.wizardStep===3){return common+`<div class="grid two" style="margin-top:18px">${block('04 / Start recording and release','Keep the target held. Press Start, then release only on the cue.',`${releaseDiagram('release')}
 <div class="callout"><span class="callout-icon">✓</span><div><strong>Protocol protects your first swing</strong><p>${status.pc_reference?'Studio saves the full raw signal and checks for departure on the computer. Wait for Release now on this screen.':'The ESP32 buffers the pre-release samples and detects motion onset before downloading the complete raw record.'}</p></div></div>
 <div id="capture-state" role="status" class="feature-mono">${esc(status.busy?(status.connection_message||status.capture_message):'Waiting for Start')}</div><div class="progress-track" style="margin-top:9px"><span id="capture-progress-fill" style="width:${status?.capture_progress||0}%"></span></div>
 <div class="controls">${status.busy?button('Stop and keep data','cancel-capture','outline'):
    button('Start capture — release on cue','start-capture','primary',status.next_reference!=='ARM'?'disabled':'')+button('Back to equilibrium','back-step','outline')}</div>`)}
 ${block('Your physical actions','Avoid timing and friction errors',`<ul class="quality-list"><li>Hold the target still at the saved ruler position.</li><li>Press Start. Wait for the explicit release cue before letting go.</li><li>Do not push, twist, tap the spring or touch the vessel.</li><li>Let the recording finish; the device stores the complete waveform.</li><li>If the connection drops, do not unplug until using Recover last capture.</li></ul>
 ${info('VS5 stores up to 3,200 samples at a target 100 Hz. USB download uses numbered blocks and FNV checksums. The true achieved timing is measured from timestamps after transfer.')}`)}</div>`}
 if(S.wizardStep===4){let trial=sum?.trials?.find(t=>t.id===status.last_trial)||sum?.trials?.at(-1),f=trial?.features||{},a=trial?.analysis||{},fatal=f.fatal||[];let passed=Boolean(trial?.accepted);
 if(a.motion)return common+motionResult(trial);
 const response=trial.source==='physical'?'<div id="provisional" data-sample="'+esc(S.experimentId)+'" data-trial="'+esc(trial.id)+'">Checking saved response…</div>':'';
 return common+response+`<div class="grid two" style="margin-top:18px">${block('05 / Review the release','Inspect signal quality before the next attempt.',`<div class="row-between">${chip(trial.source==='demo'?'DEMO · PRACTICE':passed?'SENSOR QUALITY ACCEPTED':'REVIEW / RETEST',trial.source==='demo'?'warn':passed?'good':'bad')}<span class="small muted">Saved ${sum?.attempts||0} trial(s)</span></div>
 <p class="notice-inline">${passed||a.practice_passed?(completed>=target?'Review spread and export this series.':'Next, return to equilibrium for a fresh release.'):'Excluded. '+esc(trial.reason||'Review sensor quality.')+' Check the hold and retry from equilibrium.'}</p>
 <p>Magnetic decay proxy ${unit(f.magnetic_decay_index_per_s,'s⁻¹',3)} · Probe ${unit(trial.temperature,'°C',2)} · Difference from FINAL4 ${Number.isFinite(f.magnetic_decay_index_per_s)&&Number.isFinite(f.final4?.observed_decay_index_per_s)?unit(Math.abs(f.magnetic_decay_index_per_s-f.final4.observed_decay_index_per_s),'s⁻¹',3):'unavailable'}</p>
 ${a.chart?.length?'<div class="plot-box" style="margin-top:13px"><canvas id="trial-wave" class="plot"></canvas><div class="plot-caption">Normalized magnetic response (dimensionless) · seconds after release</div></div>':'<p>No processed trace available. Open the raw recording to inspect this attempt.</p>'}
 <div class="line-stats" style="margin-top:14px"><div class="mini-stat"><span>Frequency</span><strong>${unit(f.frequency_hz,'Hz',3)}</strong></div><div class="mini-stat"><span>Magnetic D</span><strong>${unit(f.magnetic_decay_index_per_s,'s⁻¹',3)}</strong></div><div class="mini-stat"><span>Normalized E5</span><strong>${unit(f.E5_signal_s,'s',3)}</strong></div></div>
 <details class="details" style="margin-top:13px"><summary>Advanced sampling, motion and fit diagnostics</summary><div class="details-body"><div class="table-wrap"><table class="table compact"><tbody>
 <tr><td>Fresh sensor samples / second</td><td>${unit(f.sample_rate_hz,'Hz',2)}</td></tr>
 <tr><td>Fresh readings / ticks</td><td>${num(f.timing?.fresh,0)} / ${num(f.timing?.ticks,0)}</td></tr>
 <tr><td>Fresh gap / jitter SD</td><td>${unit(f.timing?.max_fresh_gap_ms,'ms')} / ${unit(f.timing?.jitter_ms,'ms')}</td></tr>
 <tr><td>Stale / overrun flags / overflow</td><td>${num(f.timing?.stale,0)} / ${num(f.timing?.overrun_flags,0)} / ${num(f.timing?.overflow,0)}</td></tr>
 <tr><td>Before / after · ${esc(a.temperature_source)}</td><td>${unit(a.temperature_before_c,'°C')} / ${unit(a.temperature_after_c,'°C')}</td></tr>
 ${f.relaxation?`<tr><td>Relaxation fit · slower rate</td><td>${unit(f.relaxation.slow_per_s,'s⁻¹',4)}</td></tr><tr><td>Slow relaxation · fit RMS</td><td>${num(f.relaxation.rms,5)}</td></tr>`:''}
 <tr><td>Bus errors / late ticks</td><td>${num(f.timing?.bus_errors,0)} / ${num(f.timing?.late_ticks,0)}</td></tr>
 <tr><td>Sequence / time errors</td><td>${num(f.timing?.sequence_errors,0)} / ${num(f.timing?.timestamp_errors,0)}</td></tr>
 <tr><td>Largest timestamp gap</td><td>${unit(f.max_gap_ms,'ms',2)}</td></tr>
 <tr><td>Damped angular frequency ωd (conditional)</td><td>${unit(f.final4?.omega_d_rad_s,'rad/s',3)}</td></tr>
 <tr><td>Mechanical β (model-conditional, not automatically validated)</td><td>${unit(f.model_beta_conditional_per_s,'s⁻¹',4)}</td></tr>
 <tr><td>Damping ratio ζ (model-conditional)</td><td>${unit(f.model_zeta_conditional,'',4)}</td></tr>
 <tr><td>Detected release time in buffer</td><td>${unit(f.release_time_s,'s',3)}</td></tr>
 <tr><td>Magnetic baseline noise / normalized</td><td>${num(f.noise_normalized,5)}</td></tr>
 <tr><td>Three-axis off-path residual ratio</td><td>${num(f.orthogonal_ratio,4)}</td></tr>
 <tr><td>Corrected isolated data points</td><td>${num(f.repaired_axes,0)}</td></tr>
 <tr><td>Motion basis</td><td>${esc(f.motion_basis||'Historical analysis')}</td></tr>
 ${f.ruler?`<tr><td>Signed ruler · ${esc(f.ruler.revision.slice(0,10))}</td><td>${esc(f.ruler.training_session.name)} · checked ${esc(f.ruler.applicable_mm.join(' to '))} mm · uncertainty screen ${num(f.ruler.uncertainty_mm,3)} mm</td></tr>
 <tr><td>Calibrated peak-to-peak displacement</td><td>${unit(f.calibrated_z_peak_to_peak_mm,'mm',3)}</td></tr>`:''}
 <tr><td>Velocity estimate · 99th percentile</td><td>${f.ruler?unit(f.peak_velocity_m_s,'m/s',4):'Withheld'}</td></tr>
 </tbody></table></div><p class="muted small">β, ζ and ωd are not forced when the signal/oscillator model does not support them. Real m/s requires a verified physical position calibration. Raw original CSV is always preserved.</p>
 ${(f.warnings||[]).length?callout('Additional analysis cautions',f.warnings.join('; '),'warn'):''}</div></details>
 <div class="callout ${fatal.length?'danger':'good'}"><span class="callout-icon">${fatal.length?'!':'✓'}</span><div><strong>${fatal.length?'Not a qualified capture':'Recording and analysis saved'}</strong><p>${esc(trial?.reason||'Examine the analysis status.')}</p></div></div>
 <div class="controls">${completed>=target?button('See experiment summary  →','show-experiment','primary'):button(passed||a.practice_passed?'Next release  →':'Retry from equilibrium','next-release')}${button('Raw and processed traces','replay-trial','outline',`data-id="${trial.id}"`)}${button('Compare models','analyse-record','outline',`data-id="${trial.id}"`)}${button('Export raw records','export-current','outline')}</div>`)}
 ${block('What do these results mean?','Understand each engineering quantity before using it',`<ul class="quality-list"><li><strong>Magnetic D (s⁻¹):</strong> descriptive decay of the magnetic response, not automatically mechanical β.</li><li><strong>Frequency (Hz):</strong> cycles per second if enough valid turns were observed.</li><li><strong>E5 (s):</strong> integral of squared normalized magnetic response for 5 s. Not joules.</li><li><strong>β and ζ:</strong> only physical parameters after independent model/geometric validation.</li></ul>
 ${fatal.length?callout('Why it failed',fatal.join('; '),'warn'):''}${info('Repeating trials estimates variability, not absolute accuracy. Real viscosity still requires independently known fluids measured at comparable temperature, geometry and release amplitude.')}`)}</div>
 ${completed>=target?experimentResultPanel(sum):''}`}
 return common;}
function reportPanel(sum){
 const r=sum.completion;
 if(!r)return '';
 const rows=r.groups.map(g=>{
  const temperatures=g.temperature_range_c;
  return `<h3>${esc(g.label)} · ${g.trial_ids.length} releases</h3>
  <p class="small muted">${esc(g.quality||'Version unavailable')} · ${temperatures?temperatures.map(v=>num(v,2)).join(' – ')+' °C':'Temperature unavailable'}${g.comparable?'':' · condition unverified, kept separate'}</p>
  <div class="table-wrap"><table class="table repeat-table"><thead><tr><th>Feature</th><th>n</th><th>Mean</th><th>SD</th><th>CV (%)</th></tr></thead>
  <tbody>${Object.values(g.statistics).map(m=>`<tr><td>${esc(m.label)} (${esc(m.unit)})</td><td>${m.n}</td><td>${num(m.mean,5)}</td><td>${num(m.sd,5)}</td><td>${num(m.cv_percent,2)}</td></tr>`).join('')}</tbody></table></div>`;
 }).join('');
 return block('Release report',`${sum.accepted} physical accepted · ${sum.practice_completed} practice · ${sum.attempts} attempts`,
 (rows||callout('No qualifying releases','Check rejected attempts and repeat from equilibrium.'))+
 (r.viscosity_cP!=null?callout(`Empirical estimate · ${cp(r.viscosity_cP)} cP · ${cp(r.kinematic_cSt)} cSt`,
   r.physical_validation+' '+r.limitation):callout('Physical calibration status',r.limitation,'warn'))+
 `<details class="details"><summary>How to read these numbers</summary><div class="details-body">
 Only eligible features enter each mean. Sample standard deviation (SD) needs at least two observations. CV = 100 × SD / |mean| and is unavailable at zero mean. A dash means unavailable. Groups separate sources and quality versions. Matched releases need the saved setup, stroke within 5% or 0.25 mm (whichever is larger), and temperature span up to 2 °C for fluids. These are grouping rules, not a validation of measurement accuracy.
 <p>${esc(r.scientific_source)}</p></div></details>`,'release-report');
}
function experimentResultPanel(sum){
 const e=sum.experiment;
 if(sum.trials.every(t=>t.source==='demo'))return reportPanel(sum)+`<div class="controls">${button('Connect real ESP32','open-connect','outline')}${button('Export practice records','export-current','outline')}</div>`;
 return reportPanel(sum)+`<div class="workspace-controls"><a href="/web/hub.html">Validate in Calibration hub →</a>
 ${e.kind==='air'?'':e.kind==='known'?button('Check reference-model readiness','train-fluid-model','outline'):button('Inspect validated reference','infer-current','outline')}
 ${button('Check V6 inputs','v6-check','outline')}
 ${button('Run conditional physics comparison','virtual-last','outline')}</div><div id="inference-result" class="callout warn" style="display:none"></div>`;
}
async function analysisPage(){
 const ai=S.page==='scientist';
 const id=S.experimentFocus||S.experiments[0]?.id;
 const sum=id?await api('/experiments/'+id):null;
 const page=pageTitle(ai?'OFFLINE ASSISTANT':'SAVED EVIDENCE',ai?'AI scientist':'Results & analysis',
 ai?'Open a release and ask a question below its analysis. Local rules work without a language model. Answers cannot override quality checks.':'Open a sample to see repeatability, compare models or replay the original waveform.');
 const example=button('Explore a synthetic example','analyse-example',sum?.trials.length?'outline':'primary');
 const intro=block(ai?'Explain a release':'Select a sample',ai?'Try “Why was viscosity withheld?” or “What should I check next?”':'Exports include CSV, JSON, a printable report and the original trial files.',
 `<div class="workspace-controls">${example}<button class="btn btn-outline" data-page="history">Experiment library</button></div>`);
 if(!sum)return page+intro+callout('No saved samples','Start a fluid test or use the synthetic example above.');
 S.experimentFocus=id;
 const select=`<div class="form-field"><label for="result-sample">Sample</label><select id="result-sample">${S.experiments.map(e=>`<option value="${esc(e.id)}" ${id===e.id?'selected':''}>${esc(e.label)} · ${esc(e.kind)} · ${esc(e.created)}</option>`).join('')}</select></div>`;
 const trials=[...sum.trials].reverse().map((t,i)=>`<div class="task-row"><div><strong>Release ${sum.trials.length-i} · ${esc(t.source)}</strong><p>${esc(t.reason)}</p></div>
 ${button(ai?'Open & ask':'Compare models','analyse-record',i?'outline':'primary',`data-id="${esc(t.id)}"`)}
 ${button('Replay','replay-trial','outline',`data-id="${esc(t.id)}"`)}</div>`).join('');
 return page+`<div class="grid two">${intro}${block('Saved releases', '',select+`<div class="controls">${button('Export ZIP','export-focused','outline')}${button('Resume','resume-experiment','outline',`data-id="${esc(id)}"`)}</div>`)}</div>
 ${sum.trials.some(t=>t.source==='physical')?'<section class="card"><h2>Viscosity result</h2><div id="provisional" data-sample="'+esc(id)+'" data-trial="'+esc(sum.trials.filter(t=>t.source==='physical').at(-1).id)+'">Checking saved motion…</div></section>':''}
 ${motionSummary(sum)}<section class="card">${trials||'No captures yet. Resume this sample from equilibrium.'}</section>`+(ai?'':reportPanel(sum));
}
function magnetometerSummary(){
 const st=S.status,recording=st?.raw?.active;
 const cfg=recording?st.raw.configuration:connectionState(st)==='connected'?st?.identity?.magnetometer:null;
 if(!st?.connected||!cfg)return 'Register readback unavailable. Verify the installed part separately.';
 const source=recording?'Recording start · ':'Connection snapshot · ';
 if(!cfg.configuration_matches)return source+'Register mismatch or read failure. Sensor identity is unverified. Preserve failed attempts for diagnosis.';
 return source+cfg.profile+' register pattern · ±'+cfg.range_gauss+' G · '+cfg.odr_hz+' Hz conversions · '+cfg.sample_target_hz+
   ' Hz sampling target · OSR '+cfg.osr+' · '+cfg.mode+'. Chip identity requires a bench check.';
}
const referenceLabels={equilibrium:'Equilibrium',positive:'Positive hold',negative:'Negative hold',hold:'Hold'};
const refPath=(boot,rid)=>'/raw/'+boot+'/'+rid+'/references';
const refVector=v=>v.map(x=>num(x,2)).join(' / ');
function referenceButton(r){
 return button('Review references','ref-review','outline',`data-boot="${r.boot_id}" data-rid="${r.recording_id}"`);
}
function referenceSummary(item){
 const span=item.stop>item.start?`rows ${item.start}–${item.stop-1}`:'no rows yet';
 return `${referenceLabels[item.role]} · ${span} · ${item.status}`;
}
function referencePlot(report){
 const data=report.preview;
 if(!data.length)return '<p>Waiting for the first committed observation.</p>';
 const series=[0,1,2].map(axis=>{
   const values=data.flatMap(([,v])=>v?[v[axis]]:[]);
   const lo=Math.min(...values),hi=Math.max(...values),base=axis*48;
   const color=['#087e81','#375abb','#9b541d'][axis];
   let pen=false,path='';
   data.forEach(([tick,v],i)=>{
     if(!v){pen=false;return}
     const dt=i?(tick-data[i-1][0])>>>0:0;
     const x=112+406*i/Math.max(1,data.length-1),y=base+40-32*(hi===lo ? 0.5 : (v[axis]-lo)/(hi-lo));
     path+=(pen&&dt>0&&dt<=15000?'L':'M')+x.toFixed(2)+' '+y.toFixed(2)+'h0.01';
     pen=true;
   });
   const range=values.length?lo+'…'+hi:'no fresh XYZ';
   return `<text x="1" y="${base+17}" font-size="12" fill="${color}">B${'xyz'[axis]}</text>
     <text x="1" y="${base+34}" font-size="11">${range}</text>
     <path stroke="${color}" fill="none" stroke-width="1.8" stroke-linecap="round" d="${path}"/>`;
 }).join('');
 const marker=report.focus==null?'':`<path d="M${112+406*(report.focus-report.preview_start)/Math.max(1,data.length-1)} 0v144" stroke="#a2392c" stroke-width="2" stroke-dasharray="4 2"/>`;
 return `<svg width="100%" viewBox="0 0 520 144" role="img" aria-label="Fresh XYZ counts by row. Each axis uses its own scale">${series}${marker}</svg>
   <p class="small">Rows ${report.preview_start}–${report.preview_start+data.length-1} · counts by row, separate scales. Lines break at missing readings and timing gaps.</p>`;
}
function referenceCard(item,eq,index){
 const detail=item.xyz?`<p>XYZ · ${refVector(item.xyz)} counts<br>Uncertainty · ± ${refVector(item.uncertainty)} counts</p>
   <p class="small">Used rows ${item.used_start}–${item.used_stop-1} · ${num(item.duration_s,3)} s · ${item.stationary?'steady window':'motion suspected'}</p>
   ${item.snr!=null?`<p>Hold separation SNR · ${num(item.snr)} ×</p>`:''}
   ${item.secant_counts_per_mm?`<p>Average change · ${refVector(item.secant_counts_per_mm)} counts/mm over ${cp(item.distance_mm)} mm</p>`:''}
   <details><summary>Noise and trend</summary><p class="small">MAD · ${refVector(item.mad)} counts<br>
   Local noise · ${refVector(item.noise)} counts<br>Trend · ${refVector(item.drift_counts_s)} counts/s<br>
   Covariance (counts²)<br>${item.covariance.map(refVector).join('<br>')}</p></details>`:'';
 return `<div class="card" style="padding:14px;margin-top:10px">
   <strong>${esc(referenceSummary(item))}</strong> ${eq===item.id?chip('Comparison equilibrium'):''}
   <p class="small">${esc(item.utc)} · ${item.fresh_rows} fresh · ${item.gaps} timing breaks${item.source_sha256?' · revised after saving':''}</p>
   ${detail}${item.distance_mm&&!item.secant_counts_per_mm?`<p>Entered offset · ${cp(item.distance_mm)} mm. Change per mm unavailable.</p>`:''}
   ${item.reasons.map(s=>'<p>'+esc(s)+'</p>').join('')}
   ${item.flags.includes('STRONG_FIELD')?'<p>Strong field. Check model range separately.</p>':''}
   ${item.flags.length?'<p class="small">'+esc(item.flags.join(' · '))+'</p>':''}
   ${item.stop>item.start?button('Inspect this interval','ref-inspect','outline','data-index="'+index+'"'):''}</div>`;
}
let currentReview=null;
async function openReferences(boot,rid,range='',draft=null){
 const report=await api(refPath(boot,rid)+range);
 currentReview=report;
 const items=report.references,latest=items.at(-1),role=draft?.role||latest?.role||'equilibrium';
 const allow=report.source_sha256||isLiveReference(report);
 let editor='';
 if(allow&&report.rows){
   const roles=['equilibrium','positive','negative'];
   if(role==='hold')roles.push('hold');
   const options=roles.map(k=>`<option value="${k}" ${k===role?'selected':''}>${referenceLabels[k]}</option>`).join('');
   const limits=`min="0" max="${report.rows-1}" step="1" required`;
   editor=`<div class="grid two"><div class="form-field"><label for="ref-role">Reference</label><select id="ref-role">${options}</select></div>
    ${field('Measured offset magnitude (mm)','ref-mm','number',draft?.mm??latest?.distance_mm??'','Optional for holds only.','min="0" step="any"')}
    ${field('First row','ref-first','number',report.preview_start,'',limits)}
    ${field('Last row, included','ref-last','number',report.preview_start+report.preview.length-1,'',limits)}</div>
    <p class="small">Choose up to 500 rows. Aim for at least 20 fresh rows during a steady hold. Each choice adds to history.</p>
    <div class="controls">${button('Preview rows','ref-preview','outline')}${button('Save selection','ref-save')}</div>`;
 }
 modal('Reference review',`<p>Recording ${rid} · boot ${boot} · ${report.rows} committed rows</p>
   <p class="small">${report.source_sha256?'Changes stay in the local profile, separate from the original Evidence ZIP.':allow?'Recording continues. Close this window to stop and save.':'Resume or finish saving before changing intervals.'}</p>
   ${referencePlot(report)}${editor}
   <h3 style="margin-top:18px">Selection history</h3>
   <p class="small">Newest first. Holds use the indicated equilibrium. Uncertainty is a local estimate. These references cannot qualify a trial.</p>
   ${items.map((it,i)=>referenceCard(it,report.equilibrium_id,i)).reverse().join('')||'<p>No reference intervals saved yet.</p>'}`);
 const roleInput=$('#ref-role'),mm=$('#ref-mm');
 if(roleInput){
   const signed=()=>['positive','negative'].includes(roleInput.value);
   roleInput.onchange=()=>{mm.value='';mm.disabled=!signed()};
   mm.disabled=!signed();
 }
}
function isLiveReference(report){
 const r=S.status?.raw;
 return r?.active&&r.state==='LIVE'&&report.boot_id===r.boot_id&&report.recording_id===r.recording_id;
}
async function editReference(action,b){
 const report=currentReview,{boot_id,recording_id,source_sha256}=report;
 const item=action==='ref-inspect'?report.references[Number(b.dataset.index)]:null;
 const start=item?item.start:$('#ref-first').valueAsNumber,stop=item?item.stop:$('#ref-last').valueAsNumber+1;
 const role=item?item.role:$('#ref-role').value,mm=item?item.distance_mm:$('#ref-mm').value;
 if(!Number.isInteger(start)||!Number.isInteger(stop)||start<0||stop<=start||stop>report.rows||stop-start>500)
   return toast('Choose 1 to 500 whole rows inside this recording.','warn');
 if(action!=='ref-save')return openReferences(boot_id,recording_id,`?start=${start}&stop=${stop}`,{role,mm:mm??''});
 const label=role==='equilibrium'?'EQUILIBRIUM':'HOLD',reference={start,stop};
 if(label==='HOLD'&&role!=='hold'){
   reference.side=role;
   if(mm!=='')reference.distance_mm=Number(mm);
 }
 if(source_sha256)await api(refPath(boot_id,recording_id),'POST',{label,reference,source_sha256});
 else await api('/raw/mark','POST',{boot_id,recording_id,label,reference});
 toast('Selection saved. Earlier choices are preserved.','success');
 releaseSummary=null;
 await openReferences(boot_id,recording_id);
}
let capturePlan={duration_s:300,pre_s:2,post_s:20,stop_after_mark:false};
function recordingOptions(){
 const p=capturePlan;
 modal('Recording limits',`<p>Recording starts immediately. The PC keeps every received row, including motion outside the release window.</p>
   ${field('Total time limit (s)','raw-duration','number',p.duration_s,'1 to 1,800 seconds. Stop and save is always available.','min="1" max="1800" step="any"')}
   <div class="grid two">
   ${field('Before release (s)','raw-before','number',p.pre_s,'Wait at least this long before releasing.','min="0" step="any"')}
   ${field('After release (s)','raw-after','number',p.post_s,'At least 0.1 seconds.','min="0.1" step="any"')}</div>
   <label><input type="checkbox" id="raw-timed" ${p.stop_after_mark?'checked':''}> Stop after the first manual release mark plus the after-release time</label>
   <p class="small">Without a manual mark, the total limit still applies. The detector reviews the saved trace. It cannot stop a recording. The PC also requests stop at 180,000 rows, a 64 MiB journal or low free space. Pending samples are drained.</p>`,
   button('Apply limits','raw-options-save'));
}
function applyRecordingOptions(){
 const duration_s=$('#raw-duration').valueAsNumber,pre_s=$('#raw-before').valueAsNumber,post_s=$('#raw-after').valueAsNumber;
 if(!(duration_s>=1&&duration_s<=1800&&pre_s>=0&&post_s>=.1&&pre_s+post_s<=duration_s))
   return toast('Check the time limits. Before and after must fit within the total.','warn');
 capturePlan={duration_s,pre_s,post_s,stop_after_mark:$('#raw-timed').checked};
 modalClose();refreshRawPanel();
}
const releasePath=(boot,rid)=>'/raw/'+boot+'/'+rid+'/release';
let releaseSummary=null,releaseReport=null;
function releaseButton(r){
 return button('Review release','release-review','outline',`data-boot="${r.boot_id}" data-rid="${r.recording_id}"`);
}
function onsetLabel(report){
 if(report.selected_source==='reviewed')return report.selected_row==null?'Reviewed · no reliable release':'Reviewed release · row '+report.selected_row;
 if(report.selected_row!=null)return 'Suggested onset · row '+report.selected_row;
 return report.automatic.status==='ambiguous'?'Ambiguous movement · review release':'No clear release · review manually';
}
function updateReleaseSummary(r){
 if(!r?.receipt||r.active||r.state!=='SAVED')return;
 const path=releasePath(r.boot_id,r.recording_id);
 if(releaseSummary?.path===path)return;
 const entry=releaseSummary={path,text:'Checking saved trace for release…'};
 api(path).then(report=>{entry.text=onsetLabel(report)}).catch(()=>{entry.text='Release check unavailable. Open review for details.'});
}
async function openRelease(boot,rid,focus=null){
 const path=releasePath(boot,rid);
 const report=await api(path+(focus==null?'':'?focus='+focus));
 releaseReport=report;
 if(releaseSummary?.path===path)releaseSummary.text=onsetLabel(report);
 const auto=report.automatic,w=report.window;
 const jump=(row,label)=>button(label,'release-jump','outline',`data-row="${row}"`);
 const candidates=auto.candidates.map(e=>`<div class="card" style="margin:8px 0;padding:12px">
   <strong>Row ${e.row} · ${esc(e.trajectory)}</strong>
   <p>Onset bracket · rows ${e.low}–${e.high} (${num(e.span_ms,1)} ms)</p>
   <p class="small">${e.matches_hold?'Departure matches the reviewed hold.':'Local XYZ change without a matching hold.'} ${e.toward_equilibrium==null?'':e.toward_equilibrium?'Initially toward equilibrium.':'Initial motion is away from equilibrium.'}</p>
   <details><summary>Motion evidence</summary><p>XYZ rate · ${refVector(e.velocity_counts_s)} counts/s<br>Change score · ${num(e.change_score)}<br>Observed follow-up · ${num(e.followup_ms,1)} ms</p></details>
   ${jump(e.row,'Inspect row '+e.row)}</div>`).join('');
 const marks=report.manual.map(m=>`<p>${esc(m.utc)} · ${m.committed_rows?jump(m.committed_rows-1,'Last saved row '+(m.committed_rows-1)):'No committed row yet'}</p>`).join('');
 const history=report.revisions.slice().reverse().map(c=>`<p>${esc(c.utc)} · ${c.row==null?'No reliable release':jump(c.row,'Reviewed row '+c.row)}</p>`).join('');
 const interval=w?`<p>Window · rows ${w.start}–${w.stop-1} · ${num(w.pre_s,3)} s before and ${num(w.post_s,3)} s after · ${w.invalid_rows} invalid rows</p>
   ${w.pre_short||w.post_short?callout('Partial window','The requested span reaches a timing break or a recording boundary.','warn'):''}`:'';
 const editor=report.rows?`${referencePlot(report)}
   <p class="small">Dashed line · row ${report.focus} · ${report.preview[report.focus-report.preview_start][1]?'fresh XYZ':'no fresh XYZ'}. Preview a row, then save your interpretation.</p>
   ${field('Release row','release-row','number',report.focus,`0 to ${report.rows-1}, matching the CSV index.`,`min="0" max="${report.rows-1}" step="1"`)}
   <div class="controls">${button('Preview row','release-preview','outline')}${button('Save release row','release-save')}${button('No reliable release','release-none','outline')}</div>`:'';
 modal('Release review',`<p>Recording ${rid} · boot ${boot} · ${report.rows} rows</p>
   <h3>${esc(onsetLabel(report))}</h3>${interval}
   ${report.plan?`<p class="small">Requested · ${report.plan.pre_s} s before and ${report.plan.post_s} s after. Total limit ${report.plan.duration_s} s.</p>`:''}
   ${editor}
   ${report.rows?preprocessingPanel('/raw/'+boot+'/'+rid):''}
   <h3>Automatic check · ${esc(auto.status)}</h3>
   <p class="small">The bracket describes observed motion. The exact physical release may be earlier. ${report.settings_known?'':'Recording settings unavailable.'}</p>
   ${candidates||'<p>'+esc(auto.reason||'No sustained departure found in continuous fresh observations.')+'</p>'}
   <h3>Manual marks</h3><p class="small">The PC logged your action after the indicated row. Reception can lag motion.</p>${marks||'<p>No manual marks.</p>'}
   <h3>Review history</h3><p class="small">Corrections stay in this profile. They preserve the original evidence and do not qualify a trial.</p>${history||'<p>No corrections yet.</p>'}`);
}
async function editRelease(action,b){
 const r=releaseReport;
 const row=action==='release-none'?null:action==='release-jump'?Number(b.dataset.row):$('#release-row').valueAsNumber;
 if(row!==null&&(!Number.isInteger(row)||row<0||row>=r.rows))return toast('Select an observed row in this recording.','warn');
 if(action==='release-save'||action==='release-none'){
   await api(releasePath(r.boot_id,r.recording_id),'POST',{source_sha256:r.source_sha256,row});
   toast('Release review saved. Original marks preserved.','success');
 }
 await openRelease(r.boot_id,r.recording_id,row);
}
async function chooseWorkflow(){
 const samples=await api('/experiments');
 const options=samples.map(e=>`<option value="${esc(e.id)}">${esc(e.label)} · ${esc(S.apparatus.find(a=>a.id===e.apparatus)?.name||e.apparatus)} · ${esc(e.created)}</option>`).join('');
 modal('Guided recording',`<p>Record the complete motion in one run. Use the PC for each step. The LCD stays on the transfer prompt if supported.</p>
   ${options?`<div class="form-field"><label for="flow-sample">Sample and apparatus</label><select id="flow-sample">${options}</select></div>
   <p>${capturePlan.duration_s} s total · ${capturePlan.pre_s} s before · ${capturePlan.post_s} s after · ${capturePlan.stop_after_mark?'Timed stop after manual mark':'Stop manually or at the time limit'}</p>`:'<p>Create a sample to begin.</p>'}`,
   button('New sample','flow-new','outline')+(options?button('Start recording','flow-start'):''));
}
async function beginWorkflow(experiment_id,plan,repeat_of){
 const r=S.status?.raw;
 if(!r||S.status.busy||S.status.can_recover||['LIVE','STOPPED'].includes(r.state))throw Error('Recover any pending transfer before starting.');
 const key={boot_id:r.boot_id,recording_id:r.recording_id+1,plan,workflow:{experiment_id,repeat_of}};
 const state=await api('/raw/start','POST',key);
 modalClose();S.status=state;observedAt=performance.now();S.sensorSamples=[];S.sensorSnap=null;
 S.experimentId=null;S.exp=null;S.wizardStep=0;S.awaitingCapture=false;
 S.page='sensor';location.hash='#sensor';cueUntil=0;
 await render();
 $('#raw-panel')?.scrollIntoView({block:'center'});
}
let cueUntil=0;
function flowPrompt(r){
 const step=r.guide.step;
 if(!r.active||r.state!=='LIVE'||S.status.phase!=='raw_recording')return '';
 const limit=r.workflow.placement?.available_mm;
 if(!r.guide.released&&limit&&(r.workflow.planned_mm>=limit||r.guide.distance_mm>=limit)){
  return '<strong>Check travel before continuing</strong><p>The stroke reaches the measured limit. The cue is paused. Review the setup and preserve this recording.</p>';
 }
 const current=performance.now()-observedAt<1200&&r.cue_ready;
 if(step==='cue'&&current&&performance.now()<cueUntil)return '<div class="flow-cue">Release gently now · Mark release as you let go</div>';
 const messages={
   settle:['1 · Let the ball settle','Mark equilibrium when ready. You can revise an imperfect reference later.'],
   negative:['2 · Measure the opposite hold','Move to the negative side, enter the measured distance and mark − hold.'],
   return:['3 · Return to equilibrium','Let the ball settle again, then mark equilibrium before stretching.'],
   positive:['Measure the initial stretch','Move to the planned position. Enter the ruler reading and mark + hold.'],
   cue:['Hold the ball steady',current?'Choose Show release cue when ready, or release manually and mark it.':'Cue paused. Check incoming rows, pre-release time and time remaining. Manual marks are available.'],
   damping:['Record the damping motion','Keep clear while the ball returns to rest. Stop and save when finished, or let the timer finish.']
 };
 const [title,body]=messages[step];
 return `<strong>${esc(title)}</strong><p>${esc(body)}</p>`;
}
function flowLive(r){
 const w=r.workflow;
 if(!w||!r.guide||!r.active||r.state!=='LIVE')return '';
 return `<section class="flow-box"><div class="eyebrow">${esc(w.sample.label)} · ${esc(w.apparatus.name)} · planned ${num(w.planned_mm,1)} mm</div>
  ${w.placement?`<p>${esc(w.placement.sensor_mount)} mount · ${esc(w.placement.coordinate)} · travel limit ${num(w.placement.available_mm,2)} mm in either direction</p>`:''}
  <div id="flow-prompt" role="status">${flowPrompt(r)}</div>
  <div class="form-row">${field('Measured hold magnitude (mm)','flow-mm','number','','Leave blank if unknown. The planned stroke is never substituted.','min="0" step="any"')}
  <div class="controls">${button('Show release cue','flow-cue','primary',r.cue_ready?'':'disabled')}</div></div>
  <p class="small">Follow this screen. LCD updates pause during transfer. All marks are optional.</p></section>`;
}
function workflowButton(r){
 return button('Analyze and review','flow-review','primary',`data-boot="${r.boot_id}" data-rid="${r.recording_id}"`);
}
function projectionPlot(bins){
 if(!bins?.length)return '<p>No normalized trace. Check the release row and separation of the two references.</p>';
 const valid=bins.filter(b=>b.low!=null);
 const lo=Math.min(0,...valid.map(b=>b.low)),hi=Math.max(1,...valid.map(b=>b.high));
 const y=v=>10+126*(hi-v)/(hi-lo);
 const bars=bins.map((b,i)=>{
   const x=12+496*i/Math.max(1,bins.length-1);
   return b.low==null?'':`<path d="M${x} ${y(b.low)}V${y(b.high)}" stroke="${b.gap?'#ae5814':'#087e81'}" stroke-width="2" stroke-linecap="round"><title>Rows ${b.first}–${b.last}</title></path>`;
 }).join('');
 return `<svg width="100%" viewBox="0 0 520 150" role="img" aria-label="Normalized magnetic response by row from release">
   <path d="M12 ${y(0)}h496 M12 ${y(1)}h496" stroke="#9cb2bf" stroke-dasharray="5 4"/>${bars}</svg>
   <p class="small">Rows ${bins[0].first}–${bins.at(-1).last} · magnetic projection, equilibrium 0 and hold 1. Bars span measured minima and maxima. Orange marks gaps. No displacement conversion.</p>`;
}
function historicalEvidence(e){
 if(!e)return '';
 const fields={batch:'batch',geometry:'geometry',temperature_C:'temperature',stretch_mm:'stretch',
   chip:'chip',range_gauss:'sensor range',odr_hz:'sensor rate',firmware:'firmware',sensor_config:'sensor settings'};
 const c=e.conditions;
 const known=[c.batch,c.temperature_C!=null?`${c.temperature_C} °C`:null,c.stretch_mm!=null?`${c.stretch_mm} mm stretch`:null,
  c.chip,c.range_gauss!=null?`${c.range_gauss} G`:null,c.odr_hz!=null?`${c.odr_hz} Hz`:null,c.firmware?`firmware ${c.firmware}`:null];
 const label=e.counts?Object.entries(e.counts).map(([k,n])=>`${n} ${k}`).join(' · '):e.classification;
 return `<div class="historical-evidence small" style="overflow-wrap:anywhere;margin:10px 0">
  <strong>Source evidence · ${esc(label)}</strong>${c.batch?' · '+esc(c.batch):''}
  ${e.derived?`<br>${e.derived.rows.length} reconstructed rows in the processed copy only.`:''}
  <details><summary>Source details and limits</summary>
   <p>${esc(e.basis)} No automatic calibration.</p>
   ${known.some(Boolean)?`<p>${known.filter(Boolean).map(esc).join(' · ')}</p>`:''}
   ${c.geometry?`<p>Geometry · ${esc(c.geometry)}</p>`:''}
   ${e.unknown_fields.length?`<p>Unknown · ${e.unknown_fields.map(k=>fields[k]).join(', ')}</p>`:''}
   <p>Source SHA-256 · <code>${esc(e.sha256)}</code></p>
  </details></div>`;
}
function preprocessingPanel(path,label='Inspect signal quality'){
 return `<div class="preprocessing" style="margin:14px 0">
   ${button(label,'preprocess','outline','data-source="'+esc(path)+'/preprocessing"')}
   <div aria-live="polite"></div></div>`;
}
function processedPlot(bins){
 const values=bins.filter(x=>x.low!=null);
 if(!values.length)return '<p>No usable magnetic vectors. Inspect the original status flags.</p>';
 const low=Math.min(...values.map(x=>x.low)),high=Math.max(...values.map(x=>x.high));
 const y=v=>high===low?60:9+102*(high-v)/(high-low);
 const step=500/bins.length;
 return `<svg width="100%" viewBox="0 0 520 124" role="img" aria-label="Signed magnetic range in original row order">
   ${bins.map((p,i)=>{
     const x=10+i*step;
     return `<g><title>Rows ${p.first}–${p.last} · ${p.gap?'missing data':p.repair?'includes reconstruction':'retained'}${p.edge?' · timing break':''}</title>
       ${p.gap||p.edge?`<rect x="${x}" y="3" width="${step}" height="113" fill="#f9cfbc"/>`:''}
       ${p.low!=null?`<path d="M${x+step/2} ${y(p.low)}V${y(p.high)}" stroke="#087e81" stroke-width="1.8" stroke-linecap="round"/>`:''}
       ${p.repair?`<circle cx="${x+step/2}" cy="119" r="2.3" fill="#7046b5"/>`:''}</g>`;
   }).join('')}</svg>
   <p class="small">Rows 0–${bins.at(-1).last} · range ${num(low,3)} to ${num(high,3)}. Each bar spans a group of rows. Orange marks missing data or a clock break. Purple dots mark reconstructed rows.</p>`;
}
function recoveryPanel(d){
 const names={recording:'Recording',frequency:'Frequency',period:'Period',magnetic_decay:'Magnetic envelope loss',
  magnetic_drop_time:'Magnetic drop time',mechanical_damping:'Mechanical damping β',
  displacement:'Peak-to-peak travel',velocity:'Speed estimate',dynamic_viscosity:'Dynamic viscosity',
  kinematic_viscosity:'Kinematic viscosity'};
 const rows=Object.entries(names).map(([key,label])=>{
  const r=d.results[key],ok=r.value!=null;
  const value=key==='recording'?r.status:ok?cp(r.value)+' '+r.unit:'Withheld';
  const tag=ok&&key!=='recording'?' · '+r.status:'';
  const span=r.start==null?'':' Rows '+r.start+'–'+(r.stop-1)+'.';
  const model=r.model_revision?' Model '+r.model_revision.slice(0,12)+'.':'';
  return `<li style="margin:9px 0"><strong>${esc(label)} · ${esc(value+tag)}</strong><br><span class="small muted">${esc(r.reason+span+model)}</span></li>`;
 }).join('');
 function spans(items,title){
  if(!items.length)return '';
  return `<h4>${title}</h4><ol>${items.map(g=>`<li style="margin-bottom:8px">Rows ${g.start}–${g.stop-1} · ${g.observations} observed · ${g.skipped} omitted · ${g.turn_rows} turns<br>
   ${unit(g.period_s,'s',4)} period${g.frequency_hz?' · '+unit(g.frequency_hz,'Hz',4):''} ·
   ${g.envelope?unit(g.envelope.rate_per_s,'/s',4)+' envelope loss · rows '+g.envelope.start+'–'+(g.envelope.stop-1)+' · R² '+num(g.envelope.r2,3):esc(g.decay_reason)}
  </li>`).join('')}</ol>`;
 }
 const list=spans(d.sections,'Magnetic motion')+spans(d.mechanical_sections,'Ruler displacement');
 return `<section class="recovery"><h3>What can be recovered?</h3>
  <p class="small">Diagnostic review only. Local results do not qualify the trial. Any sample estimates come from the existing experiment report.</p>
  <ul style="padding-left:18px">${rows}</ul>
  ${d.notes.length?callout('Interpretation',d.notes.join(' '),'warn'):''}
  <details ${d.sections_count&&d.results.frequency.value==null?'open':''}><summary>Rows used and excluded</summary>
   <p>${esc(d.method)}</p>${list||'<p>No consistent alternating turns. Check the fault list and gaps.</p>'}
   ${d.sections_count>12||d.mechanical_sections_count>12?'<p>The first 12 of each type are shown. See the manifest for all stretches.</p>':''}
  </details></section>`;
}
function m2FrequencyComparison(d){
 if(!d)return '';
 if(d.unavailable)return callout('M2 frequency comparison unavailable',d.unavailable,'warn');
 const f=d.estimates;
 return `<h4>M2 frequency comparison</h4>
  <p>Rows ${d.start}–${d.stop-1} · ${num(d.grid_hz,2)} Hz grid · Savitzky–Golay filter, ${d.sg_window} points, order ${d.sg_order}</p>
  <ul><li>Turning points · ${unit(f.extrema_hz,'Hz',4)}</li>
   <li>Rising zero crossings · ${unit(f.crossing_hz,'Hz',4)}</li>
   <li>Autocorrelation · ${unit(f.autocorrelation_hz,'Hz',4)}</li>
   <li>Periodogram · ${unit(f.spectrum_hz,'Hz',4)}</li></ul>
  ${d.disagree?callout('M2 estimates differ','The spread exceeds 10% of the median. Inspect the separate estimates.','warn'):''}
  <p class="small">These comparisons use the measured hold as +1. They leave the selected method and trial decisions unchanged.</p>`;
}
function topologyComparison(d){
 if(!d)return '';
 if(d.unavailable)return callout('MathLab topology comparison unavailable',d.unavailable,'warn');
 const correction=d.effective_curvature==null?'Two measured references':'Three measured references · curvature '+cp(d.effective_curvature);
 return `<h4>MathLab · persistent peaks and troughs</h4>
  <p>Rows ${d.start}–${d.stop-1} · first 8 s after release · ${correction}</p>
  <p>${d.turns} turns · frequency ${unit(d.frequency_hz,'Hz',4)} · magnetic loss ${unit(d.magnetic_loss_per_s,'/s',4)} · log-amplitude R² ${num(d.log_amplitude_r2,3)}</p>
  <p class="small">${d.persistence_count} features exceed 0.025 in normalized amplitude. Their persistence sums to ${cp(d.persistence_sum)}.
  Persistence measures how strongly a peak or trough stands out. This comparison leaves the selected result unchanged.</p>`;
}
function knnComparison(d){
 if(!d)return '';
 if(d.unavailable)return callout('MathLab kNN comparison unavailable',d.unavailable,'warn');
 return `<h4>MathLab · nearest synthetic examples</h4>
  <p>Rows ${d.start}–${d.stop-1} · sample density ${unit(d.density_kg_m3,'kg/m³',3)} · measured hold ${unit(d.stroke_mm,'mm',3)}</p>
  <p>${d.distances.length} nearest of ${d.training_rows} simulations · unitless distance ${num(d.distances[0],3)}–${num(d.distances.at(-1),3)}</p>
  <p>${d.outside_count} of ${d.feature_count} inputs outside the training ranges · ${d.clipped_count} clipped by the model</p>
  <p class="small">Smaller distances mean more similar inputs. They cannot establish accuracy.
  The original kNN model had a 91% median error on held-out simulations. ${esc(d.withhold_reason)}</p>`;
}
function directEnergyInputs(d){
 if(!d)return '';
 const reasons=[...(d.unavailable?[d.unavailable]:[]),...d.input_issues,...d.missing_evidence];
 const inputs=[];
 if(d.density_kg_m3!=null)inputs.push('Density '+unit(d.density_kg_m3,'kg/m³',3));
 if(d.stroke_mm!=null)inputs.push('Measured hold '+unit(d.stroke_mm,'mm',4)+' ('+unit(d.stroke_m,'m',7)+')');
 if(d.alpha!=null)inputs.push('Curvature '+num(d.alpha,4));
 return `<details class="details"><summary>MathLab Direct energy · viscosity withheld</summary>
  <div class="details-body">
  ${d.grid_rows?`<p>Rows ${d.start}–${d.stop-1} · ${d.grid_rows} magnetic grid points at ${unit(d.grid_step_s*1000,'ms',2)}</p>
   <p>Largest local residual ${num(100*d.jump,3)}% · final half-second median ${num(100*d.tail_median,3)}% of hold</p>`:''}
  ${inputs.length?'<p>'+inputs.join(' · ')+'</p>':''}
  ${d.endpoint_excursion==null?'':`<p>Beyond the hold bracket ${num(100*d.endpoint_excursion,3)}% · RAW1 check limit ${num(100*d.raw_bracket_limit,3)}%</p>`}
  <ul>${reasons.map(reason=>'<li>'+esc(reason)+'</li>').join('')}</ul>
  <p class="small">This check uses magnetic observations only. No mechanical energy or viscosity was calculated.</p></div></details>`;
}
function spectrumProfile(p){
 if(!p)return '';
 const points=values=>values.map((v,i)=>`${(400*i/(values.length-1)).toFixed(2)},${(94-90*v).toFixed(2)}`).join(' ');
 return `<figure style="margin:8px 0;max-width:470px">
  <svg role="img" aria-label="Observed and steady-tone power relative to each peak" viewBox="0 0 400 98" style="display:block;width:100%">
   <path d="M0 49H400 M0 94H400" stroke="currentColor" opacity=".25" fill="none"/>
   <polyline points="${points(p.observed)}" fill="none" stroke="#07817d" stroke-width="3"/>
   <polyline points="${points(p.steady)}" fill="none" stroke="currentColor" stroke-dasharray="5 4" stroke-width="1.5"/>
  </svg>
  <div class="small row-between"><span>${cp(p.start_hz)} Hz</span><span>${cp(p.start_hz+(p.observed.length-1)*p.step_hz)} Hz</span></div>
  <figcaption class="small">Relative peak power · solid observed · dashed steady tone · center line at half power</figcaption>
 </figure>`;
}
function windingPlot(p){
 const example=p.example;
 if(!example)return '';
 const scale=83/Math.max(...example.counts.flat().map(Math.abs));
 const path=example.counts.map(([x,y])=>[110+x*scale,110-y*scale]);
 const [x,y]=path[0], [u,v]=path.at(-1);
 const i=Math.floor(path.length/3), [a,b]=path[i], [c,d]=path[i+1];
 const angle=Math.atan2(d-b,c-a)*180/Math.PI;
 return `<figure style="margin:8px 0;max-width:270px">
  <svg viewBox="0 0 220 220" role="img" aria-label="${esc(p.plane)} magnetic path around measured equilibrium" style="display:block;width:100%">
   <path d="M10 110H201 M110 210V19" stroke="currentColor" opacity=".3" fill="none"/>
   <g fill="currentColor" font-size="12"><text x="205" y="114">${esc(p.plane[0])}</text><text x="106" y="14">${esc(p.plane[1])}</text></g>
   <circle cx="110" cy="110" r="${4*p.scale_counts*scale}" fill="currentColor" opacity=".12"/>
   <path d="M106 106l8 8m-8 0l8 -8" stroke="currentColor" stroke-width="2"/>
   <polyline fill="none" stroke="#07817d" stroke-width="2.5" points="${path.map(([x,y])=>x.toFixed(2)+','+y.toFixed(2)).join(' ')}"/>
   <line x1="${u}" y1="${v}" x2="${x}" y2="${y}" stroke="currentColor" stroke-dasharray="3 2"/>
   <circle cx="${x}" cy="${y}" r="3.5" fill="currentColor"/>
   ${a===c&&b===d?'':`<path d="M6 0L-5 -5L-5 5Z" transform="translate(${a} ${b}) rotate(${angle})" fill="#07817d"/>`}
  </svg>
  <figcaption class="small">Rows ${example.start}–${example.stop-1} · equal count scales · dot at start · cross at equilibrium · dashed closing edge</figcaption>
 </figure>`;
}
function magneticWinding(d){
 if(!d)return '';
 const heading=`<h4>Magnetic winding · ${esc(d.status)}</h4>`;
 const note=d.status==='conflict'?callout('Inspect the separate stretches',d.reason,'warn'):`<p>${esc(d.reason)}</p>`;
 if(!d.runs.length)return heading+note;
 const plane=(p,n)=>{
  const label=esc(p.plane);
  if(p.winding==null)return `<p class="small">${label} · ${esc(p.status)} · ${p.resolved} of ${n} windows resolved.
   ${esc(p.reason)} ${p.common_issue?'Most frequent issue · '+esc(p.common_issue)+'.':''}</p>`;
  const sign=p.winding>0?'+'+p.winding:p.winding;
  const direction=p.winding>0?'counterclockwise':p.winding<0?'clockwise':'no net winding';
  return `<p><strong>${label} · ${sign} · ${direction}</strong>
   <br>Rows ${p.support_start}–${p.support_stop-1} · ${p.longest_streak} consecutive overlapping cycles
   <br>Minimum clearance · ${cp(p.min_clearance_scales)} noise scales</p>${windingPlot(p)}`;
 };
 const runs=d.runs.map(g=>{
  const comparison=g.spectrum?`<p class="small">Turns ${cp(g.peak_hz)} Hz · crossings ${cp(g.crossing_hz)} Hz
   <br>Spectrum ${g.spectrum.frequency_hz==null?esc(g.spectrum.status):cp(g.spectrum.frequency_hz)+' Hz'}
   · magnetic envelope ${g.envelope.rate_per_s==null?esc(g.envelope.status):cp(g.envelope.rate_per_s)+' 1/s'}</p>`:'';
  return `<div><strong>Rows ${g.start}–${g.stop-1} · ${esc(g.status)}</strong>${comparison}
   <p>${esc(g.reason)}</p>${g.planes.map(p=>plane(p,g.windows)).join('')}</div>`;
 }).join('');
 return `${heading}${note}<p class="small">${d.simulated?'Simulated input. ':''}Count loops of the magnetic signal around measured equilibrium.
   Read the first axis to the right and the second upward. A path too close to equilibrium has uncertain direction.
   This cannot establish rotation of the probe.</p>${runs}
   <p class="small">Require clearance above four noise scales on original and alternate rows.
   Unmatched estimates use different rows or are unavailable.
   ${d.run_count>d.runs.length?'Showing the first '+d.runs.length+' stretches. ':''}The ZIP lists all cycle checks.</p>`;
}
function frequencyDomain(d){
 if(!d)return '';
 const heading=`<h4>Frequency-domain comparison · ${esc(d.status)}</h4>`;
 const note=d.status==='conflict'?callout('Spectral comparison conflict',d.reason,'warn'):`<p>${esc(d.reason)}</p>`;
 if(!d.runs.length)return heading+note;
 const loss=v=>{
  if(!v)return '';
  const rate=v.rate_per_s==null?'':`<br>${cp(v.rate_per_s)} 1/s · sensitivity ${v.sensitivity_per_s.map(cp).join(' to ')} 1/s
    ${v.envelope_per_s!=null?' · robust envelope '+cp(v.envelope_per_s)+' 1/s':''}`;
  const check=v.residual_rms_fraction==null?'':`<br>Direct projection · residual RMS ${cp(100*v.residual_rms_fraction)}% of span`;
  return `<p class="small">Magnetic loss · ${esc(v.status)}. ${esc(v.reason)}${rate}${check}</p>`;
 };
 const runs=d.runs.map(g=>{
  const clock=g.clock?`<p class="small">Sampling ${cp(g.sample_hz)} Hz · jitter ${cp(100*g.clock.jitter)}%
    <br>Native bin spacing ${cp(g.resolution_hz)} Hz · upper analysis limit ${cp(g.max_supported_hz)} Hz</p>`:'';
  const peak=g.frequency_hz==null?'':`<p><strong>Hann peak ${unit(g.frequency_hz,'Hz',5)}</strong> · sensitivity ±${cp(g.sensitivity_hz)} Hz
    ${g.turn_hz!=null?`<br>Same rows · turns ${cp(g.turn_hz)} Hz · crossings ${cp(g.crossing_hz)} Hz`:''}</p>`;
  const halves=g.half_peaks_hz?`<p class="small">Half peaks ${g.half_peaks_hz.map(cp).join(' and ')} Hz</p>`:'';
  const rival=g.competitor_hz==null?'':`<p>Competing peaks at ${cp(g.peak_hz)} and ${cp(g.competitor_hz)} Hz · ${cp(100*g.relative_power)}% relative power</p>`;
  const width=g.observed_band&&g.steady_band?`<p class="small">Half-power width · observed ${cp(g.observed_band.width_hz)} Hz · steady tone ${cp(g.steady_band.width_hz)} Hz</p>`:'';
  return `<div><strong>Rows ${g.start}–${g.stop-1} · ${esc(g.status)}</strong> · ${g.observations} observations over ${cp(g.elapsed_s)} s
    ${clock}${peak}${halves}${rival}<p>${esc(g.reason)}</p>${spectrumProfile(g.profile)}${width}${loss(g.loss)}</div>`;
 }).join('');
 return `${heading}${note}<p class="small">${d.simulated?'Simulated input. ':''}A finite Hann window broadens even a steady tone.
   Loss uses the change in magnetic amplitude between halves. Width alone cannot measure damping.</p>
   ${runs}<p class="small">Sensitivity has no confidence level. ${d.run_count>d.runs.length?'Showing the first '+d.runs.length+' stretches. ':''}The manifest retains the spectral bins and checks.</p>`;
}
function turnTiming(d){
 if(!d)return '';
 const label='Peak and zero-crossing timing';
 const split=d.split_support?'<p>Missing, repaired or discontinuous rows cannot join two timing intervals.</p>':'';
 if(!d.runs.length)return `<h4>${label} · withheld</h4><p>${esc(d.reason)}</p>${split}`;
 const readout=(label,x)=>x?`<p><strong>${label} · ${unit(x.frequency_hz,'Hz',4)}</strong> · period ${unit(x.period_s,'s',5)}
   <br><span class="small">Timing sensitivity ${num(x.sensitivity_hz[0],4)}–${num(x.sensitivity_hz[1],4)} Hz · ${x.cycles} full-cycle intervals</span></p>`:'';
 const rows=d.runs.map(g=>{
  const e=g.first_crossing;
  return `<div><strong>Rows ${g.start}–${g.stop-1} · ${esc(g.status)}</strong>
   <p class="small">${g.first_tick_us}–${g.last_tick_us} µs · ${esc(g.stage.replaceAll('_',' '))} · ${g.turn_count} turns</p>
   ${readout('Peaks and troughs',g.peaks)}${readout('Zero crossings',g.zero)}
   ${e?`<p class="small">First ${esc(e.direction)} crossing · rows ${e.rows.join('–')} · ${num(e.tick_us,2)} µs.
    Frequency difference ${num(100*g.relative_difference,2)}%.</p>`:''}
   <p>${esc(g.reason)}</p></div>`;
 }).join('');
 return `<h4>${label} · ${esc(d.status)}</h4>
  ${d.status==='conflict'?callout('Timing conflict',d.reason,'warn'):`<p>${esc(d.reason)}</p>`}
  ${split}${d.simulated?'<p>Simulated input only.</p>':''}
  ${rows}
  <p class="small">Sensitivity ranges reflect local cycle variation and sampling around each event. They do not establish statistical confidence.
   ${d.run_count>d.runs.length?'Showing the first '+d.runs.length+' of '+d.run_count+' stretches. ':''}Download the manifest for every turn and crossing bracket.</p>`;
}
function logDecrement(d){
 if(!d)return '';
 const title='Magnetic logarithmic decrement · '+esc(d.status);
 const split=d.split_support?'<p>Only uninterrupted cycles are eligible. No decrement spans a repair, gap or stage boundary.</p>':'';
 if(!d.runs.length)return `<h4>${title}</h4><p>${esc(d.reason)}</p>${split}`;
 const span=values=>values.map(x=>num(x,5)).join(' to ');
 const side=(label,v)=>{
  if(!v)return '';
  if(v.status==='withheld')return `<p>${label} · withheld. ${esc(v.reason)}</p>`;
  return `<p><strong>${label} · δ = ${num(v.decrement,5)}</strong> · ${v.cycles} cycles over ${unit(v.elapsed_s,'s',6)}
   <br><span class="small">Rows ${v.start}–${v.stop-1} · magnetic loss rate ${unit(v.rate_per_s,'1/s',5)}
   <br>Cycle range ${span(v.cycle_range)} · noise sensitivity ${span(v.sensitivity)}</span></p>`;
 };
 const runs=d.runs.map(g=>`<div><strong>Rows ${g.start}–${g.stop-1} · ${esc(g.status)}</strong>
    <p>${esc(g.reason)}</p>${side('Peaks',g.peaks)}${side('Troughs',g.troughs)}
    ${g.first_weak_row==null?'':`<p class="small">Row ${g.first_weak_row} fell below the amplitude threshold. No cycle spans that row.</p>`}</div>`).join('');
 return `<h4>${title}</h4>
   ${d.status==='conflict'?callout('Compare the separate stretches and directions',d.reason,'warn'):`<p>${esc(d.reason)}</p>`}
   ${split}<p class="small">${d.simulated?'Simulated input. ':''}δ is the dimensionless natural log amplitude loss per cycle. Noise sensitivity varies the first and last amplitudes by one noise scale each. It has no confidence level.</p>
   ${runs}<p class="small">${d.run_count>d.runs.length?'Showing the first '+d.runs.length+' stretches. ':''}The manifest lists the rows, amplitudes and times of each supported cycle.</p>`;
}
function robustEnvelope(d){
 if(!d)return '';
 const heading=`<h4>Robust magnetic envelope · ${esc(d.status)}</h4>`;
 if(!d.runs.length)return heading+`<p>${esc(d.reason)}</p>`;
 const runs=d.runs.map(g=>{
  const rate=g.rate_per_s==null?'':`<p><strong>Median loss rate ${unit(g.rate_per_s,'1/s',5)}</strong>
    <br>Noise sensitivity ${g.sensitivity_per_s.map(x=>num(x,5)).join(' to ')} 1/s
    <br>Ordinary slope · ${g.ordinary?unit(g.ordinary.rate_per_s,'1/s',5):'withheld. '+esc(g.ordinary_reason)}</p>`;
  const fit=g.convergence==='direct'?`<p class="small">Direct median of ${g.pair_count} slopes · no iterations
    <br>Log residual RMS ${num(g.log_rms,5)} · median absolute residual ${num(g.median_abs_log_residual,5)}
    · ${g.outliers} large residuals</p>`:'';
  const support=g.swings?` · ${g.swings} half-swings over ${unit(g.elapsed_s,'s',6)}`:'';
  const weak=g.first_weak_rows?`<p class="small">First weak half-swing at rows ${g.first_weak_rows.join('–')}. The fit stops before it.</p>`:'';
  return `<div><strong>Rows ${g.start}–${g.stop-1} · ${esc(g.status)}</strong>${support}
    ${rate}${fit}${weak}<p>${esc(g.reason)}</p></div>`;
 }).join('');
 return `${heading}${d.status==='conflict'?callout('Envelope conflict',d.reason,'warn'):`<p>${esc(d.reason)}</p>`}
  <p class="small">${d.simulated?'Simulated input. ':''}Theil–Sen uses log half-swing amplitudes at observed time midpoints.
   Noise sensitivity varies amplitudes by one noise scale. It has no confidence level.</p>
  ${runs}<p class="small">${d.run_count>d.runs.length?'Showing the first '+d.runs.length+' stretches. ':''}Download the manifest for every fitted half-swing and residual.</p>`;
}
function linearDamping(d){
 if(!d)return '';
 const title=`<h4>Linear damping · ${esc(d.status)}</h4>`;
 const note=d.status==='conflict'?callout('Check the physical assumptions',d.reason,'warn'):`<p>${esc(d.reason)}</p>`;
 if(!d.runs.length)return title+note;
 const range=values=>values.map(cp).join(' to ');
 const runs=d.runs.map(g=>{
  const rate=g.beta_per_s==null?'':`<p><strong>Mechanical decay β · ${cp(g.beta_per_s)} 1/s</strong>
    <br>Sensitivity ${range(g.beta_range_per_s)} 1/s · ruler envelope ${cp(g.envelope_per_s)} 1/s
    <br>Damping ratio ζ · ${cp(g.damping_ratio)} · dimensionless · sensitivity ${range(g.ratio_range)}
    <br>Damped frequency ${cp(g.damped_rad_s)} rad/s · natural frequency ${cp(g.natural_rad_s)} rad/s</p>`;
  const c=g.coefficient;
  const loss=c?`<p>${c.value==null?'Coefficient withheld':`<strong>Total coefficient c · ${cp(c.value)} N·s/m</strong>
    <br>Sensitivity ${range(c.sensitivity)} N·s/m`}
    ${c.implied_mass_kg!=null?`<br>Implied effective mass ${cp(c.implied_mass_kg)} kg`:''}
    <br>${esc(c.reason)}</p>`:'';
  const check=g.convergence==='direct'?`<p class="small">Direct projection · no iterations · condition ${cp(g.condition)}
    <br>Residual RMS ${cp(g.residual_rms_mm)} mm · largest absolute residual ${cp(g.max_abs_residual_mm)} mm</p>`:'';
  return `<div><strong>Rows ${g.start}–${g.stop-1} · ${esc(g.status)}</strong>
   ${g.elapsed_s==null?'':` · ${g.observations} observations over ${cp(g.elapsed_s)} s`}
   ${rate}${loss}${check}<p>${esc(g.reason)}</p></div>`;
 }).join('');
 const rig=d.setup;
 return `${title}${note}<p class="small">Release row ${d.release_row} · signed ruler uncertainty ${cp(d.uncertainty_mm)} mm
  ${rig?`<br>Measured spring ${cp(rig.k_Nm)} N/m · moving mass ${cp(rig.mass_kg)} kg`:''}</p>
  ${runs}<p class="small">Sensitivity varies ruler positions, turn times and spring stiffness. It has no confidence level.
  These estimates cannot determine viscosity. ${d.run_count>d.runs.length?'Showing the first '+d.runs.length+' stretches. ':''}Download the manifest for turn rows and displacement residuals.</p>`;
}
function inverseIdentifiability(d){
 if(!d)return '';
 const title=`<h4>Inverse identifiability · ${esc(d.status)}</h4>`;
 if(!d.linear)return title+`<p>${esc(d.reason)} No viscosity inferred.</p>`;
 const fmt=v=>Number(v.toPrecision(5)).toString();
 const span=values=>values.map(fmt).join(' to ');
 const l=d.linear,t=l.total_N_s_m,s=d.steady;
 const headline=callout('Viscosity cannot be isolated from this release',d.reason+' '+l.reason,'warn');
 const splits=l.examples.map(e=>`<p class="small">If fluid resistance were ${fmt(100*e.fluid_share)}% of the total,
  its contribution would be ${fmt(e.fluid_N_s_m)} N·s/m and the background ${fmt(e.background_N_s_m)} N·s/m.
  With that background known exactly, relative error in total loss would be amplified ${fmt(e.fixed_background_gain)}× in the fluid term.</p>`).join('');
 const steady=!s.scenarios?`<p>Steady comparison · withheld. ${esc(s.reason)}</p>`:
  `<details class="inverse-contrast"><summary>Can different viscosities give the same steady resistance?</summary>
   <p>${esc(s.scope)} ${s.behavior==='unknown'?'The reference flow behavior is unknown.':''}</p>
   <p>At ${fmt(s.speed_m_s)} m/s with unit drag scale and zero background, the resistance ranges
   ${s.fixed_scale==='separated'?'are separate':'overlap'}. The local viscosity error amplification is ${fmt(s.inverse_gain)}×
   (range ${span(s.inverse_gain_range)}×) with speed, geometry and density held fixed.</p>
   ${s.scenarios.map(c=>`<p class="small">${c.viscosity_ratio}× reference viscosity · ${span(c.range_N_s_m)} N·s/m</p>`).join('')}
   <p>${esc(s.reason)} Both examples span ${span(s.matched_range_N_s_m)} N·s/m when the shared inputs vary together.</p>
   ${s.matched.map(c=>`<p class="small">${c.viscosity_ratio}× viscosity · drag scale ${fmt(c.drag_scale)} · background ${fmt(c.background_N_s_m)} N·s/m → total ${fmt(c.total_N_s_m)} N·s/m</p>`).join('')}
  </details>`;
 return title+headline+`<p>Rows ${d.start}–${d.stop-1} · total linear loss ${fmt(t.value)} N·s/m
  (sensitivity ${span(t.range)} N·s/m). ${d.provisional?'Refine to check competing models.':''}
  ${d.outside_calibration?'Some spring predictions exceed the calibration span.':''}</p>
  <details class="inverse-splits"><summary>Why small fluid losses are hard to resolve</summary>
   <p>Even with an exact background, a nominal fluid share up to ${fmt(100*l.zero_possible_share)}% could include zero within the sensitivity range.</p>
   <p>Two illustrative splits give identical damping. Neither split was measured.</p>${splits}
  </details>
  ${steady}<p>${esc(d.next_step)} Independent calibration remains separate.</p>`;
}
function physicalUncertainty(d){
 if(!d)return '';
 const heading=`<h4>Physical uncertainty · ${esc(d.status)}</h4>`;
 if(!d.inputs)return heading+`<p>${esc(d.reason)}</p>`;
 const t=d.temperature,f=d.fluid,m=d.models;
 const fmt=v=>Number(v.toPrecision(5)).toString();
 const span=r=>r.map(fmt).join(' to ');
 const inputs={...d.inputs,...f.inputs,...m.inputs,added_coefficient:m.isolated?.coefficient};
 const labels={mass_kg:'Moving mass (kg)',diameter_mm:'Diameter (mm)',density_kg_m3:'Density (kg/m³)',
  stiffness_N_m:'Spring stiffness (N/m)',upper_mm:'Upper position (mm)',lower_mm:'Lower position (mm)',
  equilibrium_mm:'Shared zero (mm)',dynamic_cP:'Input viscosity (cP)',speed_m_s:'Ruler and filter speed (m/s)',
  loss_per_k_s:'Total loss c/k (s)',timing_mass_per_k_s2:'Timing mass m/k (s²)',added_coefficient:'Added mass coefficient'};
 const show=(label,q,unit)=>{
  if(!q)return '';
  const lines=Object.entries(q.by_input).map(([key,r])=>{
   const effect=r[0]===r[1]?'unchanged':`${span(r)} ${unit}`;
   return `${labels[key]} · ${span(inputs[key].range)} → ${effect}`;
  });
  return `<details class="uncertainty-detail"><summary>${label} · ${fmt(q.value)} ${unit} (joint range ${span(q.range)} ${unit})</summary>
    <p class="small">Vary one input and hold the others fixed.<br>${lines.join('<br>')}</p></details>`;
 };
 return heading+`<p>${esc(d.scope)} ${esc(d.reason)} Expand a result to see which inputs affect it.</p>
  <p>Release rows ${d.start}–${d.stop-1}. The shared zero cancels from travel and still affects spring demand.
  ${d.outside_calibration?'<strong>Some spring predictions extend outside the calibration span.</strong>':''}</p>
  ${show('Vertical travel',d.travel_mm,'mm')}
  ${show('Static extension',d.static_extension_mm,'mm')}
  ${show('Minimum spring demand',d.minimum_demand_N,'N')}
  ${t.mean_C?`<p>Probe mean · ${fmt(t.mean_C.value)} ± ${fmt(t.probe_u_C)} °C · drift ${fmt(t.drift_C)} °C<br>
   Both readings with shared uncertainty · ${span(t.envelope_C)} °C${t.reference_C!=null?` · reference ${fmt(t.reference_C)} °C`:''}</p>`:''}
  <p>Fluid sensitivity · ${esc(f.status)}. ${esc(f.reason||f.basis)}
   ${f.behavior==='unknown'?'Constant viscosity is assumed. Flow behavior is unknown.':''}</p>
  ${show('Apparent viscosity',f.apparent_cP,'cP')}
  ${show(f.apparent_cP?'Apparent kinematic viscosity':'Kinematic viscosity',f.kinematic_cSt,'cSt')}
  ${show('Sphere Reynolds number',f.reynolds,'dimensionless')}
  <p>Decay models · ${esc(m.status)}. ${esc(m.reason)} ${m.provisional?'Refine to check competing models.':''}</p>
  ${m.timing?`<p class="small">Rows ${m.start}–${m.stop-1}. Shared stiffness cancels for timing only.</p>
   ${show('Timing decay · '+esc(m.timing.status),m.timing.decay_per_s,'1/s')}
   ${show('Isolated sphere decay · '+esc(m.isolated.status),m.isolated.decay_per_s,'1/s')}
   ${show('Separate scenario with added mass coefficient '+span(m.isolated.coefficient.range),m.isolated.scenario_per_s,'1/s')}`:''}
  <p class="small"><strong>Missing contributions</strong><br>${d.missing.map(esc).join('<br>')}</p>`;
}
function forceBalance(d){
 if(!d)return '';
 const title=`<h4>Signed force balance · ${esc(d.status)}</h4>`;
 const note=d.status==='conflict'?callout('Check the force models separately',d.reason,'warn'):`<p>${esc(d.reason)}</p>`;
 if(!d.runs.length)return title+note;
 const fmt=v=>Number(v.toPrecision(5)).toString();
 const milli=v=>fmt(v*1000);
 const result=(label,m)=>{
  const heading=`<strong>${label} · ${esc(m.status)}</strong>`;
  if(!m.peak)return `<p>${heading}<br>${esc(m.reason)}</p>`;
  const p=m.peak;
  return `<p>${heading}<br>Effective mass · ${milli(m.mass_kg.value)} g · relative residual ${fmt(100*m.relative_residual)}%
   <br>${m.excludes_zero} of ${m.test_count} projections exclude zero within sensitivity.
   ${m.timing_overlap===false?'The mass range disagrees with timing.':''}</p>
   <p class="small">Largest absolute residual · rows ${p.start}–${p.stop-1}, ${esc(p.phase)}<br>
   Spring ${milli(p.spring_N)} mN · total damping ${milli(p.total_loss_N)} mN · inertial demand ${milli(p.inertial_demand_N)} mN<br>
   Signed residual · ${milli(p.residual_N)} mN (sensitivity ${p.range_N.map(milli).join(' to ')} mN)</p>`;
 };
 return title+note+`<p>${esc(d.scope)} Spring plus total damping minus inertial demand.
  The relative residual limit is ${fmt(100*d.limit)}%.</p>
  <p class="small">Static offsets cancel at equilibrium. Separate drag, friction and history terms are excluded from the sum.
  ${d.tension==='withheld'?'Positive tension is assumed.':''}
  ${d.outside_calibration?'Some travel exceeds the shared spring calibration span.':''}
  ${d.provisional?'Refine to check competing models.':''}</p>`+
  d.runs.map(g=>`<div><strong>Rows ${g.start}–${g.stop-1}</strong> · equivalent loss ${fmt(g.energy_total_N_s_m.value)} N·s/m
   ${g.loss_overlap?'':'<br>Loss ranges disagree.'}${g.inertia_overlap?'':'<br>Inertia ranges disagree.'}
   ${result('Timing inertia',g.timing)}${result('Isolated sphere inertia',g.isolated)}</div>`).join('');
}
function mechanicalLoss(d){
 if(!d)return '';
 const title=`<h4>Mechanical friction and dry loss · ${esc(d.status)}</h4>`;
 const note=d.status==='conflict'?callout('Check the competing evidence',d.reason,'warn'):`<p>${esc(d.reason)}</p>`;
 if(!d.runs.length)return title+note;
 const range=(pair,scale=1)=>pair.map(v=>Number((scale*v).toPrecision(5))).join(' to ');
 const runs=d.runs.map(g=>{
  const rows=`<strong>Rows ${g.start}–${g.stop-1} · ${esc(g.status)}</strong>`;
  if(!g.friction_N)return `<p>${rows}<br>${esc(g.reason)}</p>`;
  return `<p>${rows} · ${g.turns} turns<br>
   Sliding friction · ${range(g.friction_N,1000)} mN<br>
   Total linear loss · ${range(g.linear_total_N_s_m)} N·s/m<br>${esc(g.reason)}</p>
   <p class="small">Work over the fitted turns · friction ${range(g.friction_work_J,1e6)} µJ
   · linear loss ${range(g.linear_work_J,1e6)} µJ · observed loss ${range(g.observed_loss_J,1e6)} µJ.
   The limits need not occur together.</p>`;
 }).join('');
 return title+note+`<p>${esc(d.attribution)}</p>${runs}<p class="small">${esc(d.model)}
  Contact force was not measured. See the ZIP for the complete record.</p>`;
}
function energyLoss(d){
 if(!d)return '';
 const title=`<h4>Energy dissipation · ${esc(d.status)}</h4>`;
 const note=d.status==='conflict'?callout('Check each stretch separately',d.reason,'warn'):`<p>${esc(d.reason)}</p>`;
 if(!d.runs.length)return title+note;
 const micro=value=>cp(value*1e6);
 const model=(label,m)=>m?`<p class="small">${label} · predicted loss ${micro(m.predicted_J)} µJ
   · residual RMS ${micro(m.residual_rms_J)} µJ · ${cp(m.coefficient_N_s_m)} N·s/m</p>`:'';
 const runs=d.runs.map(g=>{
  const rows=`<strong>Rows ${g.start}–${g.stop-1} · ${esc(g.status)}</strong>`;
  if(g.net_loss_J==null)return `<div>${rows}<p>${esc(g.reason)}</p></div>`;
  const c=g.coefficient_N_s_m==null?'':`<p><strong>Equivalent viscous loss · ${cp(g.coefficient_N_s_m)} N·s/m</strong>
    <br>Sensitivity ${g.coefficient_range_N_s_m.map(cp).join(' to ')} N·s/m</p>`;
  return `<div>${rows} · ${g.swings} half-swings over ${cp(g.elapsed_s)} s
    <p>Spring energy at first and last turns · ${micro(g.first_J)} and ${micro(g.last_J)} µJ
    <br><strong>${g.loss_range_J[0]>0?'Net loss':'First minus last'} · ${micro(g.net_loss_J)} µJ</strong>
    · sensitivity ${g.loss_range_J.map(micro).join(' to ')} µJ</p>
    <p class="small">Unresolved half-swing changes · ${g.unresolved} of ${g.swings}
    <br>Squared-speed integral ${cp(g.speed_integral_m2_s)} m²/s · alternate rows change it by ${cp(100*g.relative_grid_change)}%</p>
    ${model('Turn model',g.comparisons?.turn)}${model('Weak-form model',g.comparisons?.weak)}
    ${c}${g.residual_rms_J==null?'':`<p class="small">Balance residual RMS ${micro(g.residual_rms_J)} µJ · relative residual ${cp(100*g.relative_residual)}%</p>`}
    <p>${esc(g.reason)}</p></div>`;
 }).join('');
 return `${title}${note}<p class="small">Assumes a linear spring about measured equilibrium, negligible speed at turns and no external work.
   The net loss includes all damping mechanisms and cannot establish viscosity.</p>
   ${runs}<p class="small">Sensitivity ranges have no confidence level. ${d.run_count>d.runs.length?'Showing the first '+d.runs.length+' stretches. ':''}Download the manifest for turn energies and signed changes in joules.</p>`;
}
function weakForm(d){
 if(!d)return '';
 const heading=`<h4>Weak-form comparison · ${esc(d.status)}</h4>`;
 const note=d.status==='conflict'?callout('Keep the estimates separate',d.reason,'warn'):`<p>${esc(d.reason)}</p>`;
 if(!d.runs.length)return heading+note;
 const range=values=>values.map(cp).join(' to ');
 const runs=d.runs.map(g=>{
  const support=g.observations==null?'':` · ${g.observations} observations over ${cp(g.elapsed_s)} s`;
  const turn=g.turn_beta_per_s==null?'':`<p>Turn estimate β · ${cp(g.turn_beta_per_s)} 1/s · natural frequency ${cp(g.turn_natural_rad_s)} rad/s</p>`;
  const rate=g.beta_per_s==null?'':`<p><strong>Weak estimate β · ${cp(g.beta_per_s)} 1/s</strong> · sensitivity ${range(g.beta_range_per_s)} 1/s
    <br>Natural frequency ${cp(g.natural_rad_s)} rad/s · sensitivity ${range(g.natural_range_rad_s)} rad/s</p>`;
  const coefficient=g.coefficient_N_s_m==null?'':`<p>Total linear coefficient ${cp(g.coefficient_N_s_m)} N·s/m · sensitivity ${range(g.coefficient_range_N_s_m)} N·s/m</p>`;
  const checks=g.window_count==null?'':`<p class="small">${g.window_count} two-cycle windows · direct solve · scaled condition ${cp(g.condition)}
    <br>Integrated residual RMS ${cp(g.residual_rms_mm_s2)} mm/s² · relative residual ${cp(100*g.relative_residual)}%
    <br>Early and late β · ${g.group_beta_per_s.map(cp).join(' and ')} 1/s</p>`;
  return `<div><strong>Rows ${g.start}–${g.stop-1} · ${esc(g.status)}</strong>${support}
   ${turn}${rate}${coefficient}${checks}<p>${esc(g.reason)}</p></div>`;
 }).join('');
 return `${heading}${note}<p class="small">Integrate displacement against smooth test functions on the same rows as the turn estimate.
   This avoids taking derivatives of the recorded positions. The windows overlap.</p>
   ${runs}<p class="small">Sensitivity includes ruler uncertainty and the change when integrating on alternate rows.
   The coefficient also uses measured spring stiffness. These ranges have no confidence level.
   ${d.run_count>d.runs.length?'Showing the first '+d.runs.length+' stretches. ':''}The ZIP lists each window, integral and residual.</p>`;
}
function nonlinearInverse(d){
 if(!d)return '';
 const heading=`<h4>Nonlinear inverse model · ${esc(d.status)}</h4>`;
 const note=d.status==='conflict'?callout('Keep these estimates separate',d.reason,'warn'):`<p>${esc(d.reason)}</p>`;
 if(!d.runs.length)return heading+note;
 const stiffness=v=>Number(v.toPrecision(6)).toString();
 const candidate=(label,f)=>{
  if(!f)return '';
  const error=f.residual_rms_mm==null?'':` · RMS ${cp(f.residual_rms_mm)} mm`;
  const details=f.start_spread?`<br>Two starts · largest parameter difference ${cp(100*Math.max(...Object.values(f.start_spread)))}%
   · condition ${cp(f.condition)} · AICc ${num(f.aicc,1)}`:'';
  return `<p class="small"><strong>${label}</strong> · ${f.converged?'Converged':'Did not converge'}${error}${details}</p>`;
 };
 const runs=d.runs.map(g=>{
  const f=g[g.selected];
  const baseline=g.linear_rms_mm==null?'':`<p>Linear RMS ${cp(g.linear_rms_mm)} mm
   ${g.quadratic_rms_mm==null?'':` · quadratic drag RMS ${cp(g.quadratic_rms_mm)} mm`}
   ${g.quadratic_at_zero?' · fitted drag at zero':''}</p>`;
  const estimate=!f?'':`<p><strong>Cubic stiffness k₃ · ${stiffness(g.cubic_N_m3)} N/m³</strong>
   <br>${g.cubic_N_m3>0?'Hardening':'Softening'} · sensitivity ${g.cubic_range_N_m3.map(stiffness).join(' to ')} N/m³
   <br>Linear loss β · ${cp(f.beta_per_s)} ± ${cp(f.beta_sensitivity_per_s)} 1/s
   ${g.selected==='joint'?`<br>Quadratic drag q · ${cp(f.q_per_m)} ± ${cp(f.q_sensitivity_per_m)} 1/m`:''}
   <br>Implied effective mass ${cp(g.implied_mass_kg)} kg</p>`;
  return `<div><strong>Rows ${g.start}–${g.stop-1} · ${esc(g.status)}</strong>
   ${g.observations==null?'':` · ${g.observations} observations over ${cp(g.elapsed_s)} s`}
   ${baseline}${candidate('Cubic spring',g.cubic)}${candidate('Cubic spring with quadratic drag',g.joint)}
   ${estimate}<p>${esc(g.reason)}</p></div>`;
 }).join('');
 return `${heading}${note}<p class="small">Check whether spring stiffness changes with displacement.
   Assume the measured spring stiffness applies near equilibrium and effective mass stays constant.
   A positive cubic term makes the spring stiffer at larger displacements.</p>
   ${runs}<p class="small">Sensitivity ranges have no confidence level. This comparison cannot establish viscosity.
   ${d.run_count>d.runs.length?'Showing the first '+d.runs.length+' stretches. ':''}The ZIP includes solver starts, model comparisons and residuals where available.</p>`;
}
function decayLikelihood(d){
 if(!d)return '';
 const heading=`<h4>Decay likelihood · ${esc(d.status)}</h4>`;
 const note=d.status==='conflict'?callout('Check the competing estimates',d.reason,'warn'):`<p>${esc(d.reason)}</p>`;
 if(!d.runs.length)return heading+note;
 const rate=v=>Number(v.toPrecision(6)).toString();
 const range=pair=>pair.map(rate).join(' to ');
 const runs=d.runs.map(g=>{
  const check=g.refit_beta_per_s==null?'':`<p>Turn estimate ${rate(g.turn_beta_per_s)} 1/s · linear refit ${rate(g.refit_beta_per_s)} 1/s</p>`;
  const residual=g.residual_rms_mm==null?'':`<p class="small">Residual RMS ${cp(g.residual_rms_mm)} mm
   · scaled condition ${cp(g.condition)}<br>${g.max_abs_correlation==null?'Residuals too small to check correlation':
   `Largest absolute residual correlation ${cp(g.max_abs_correlation)} · limit ${cp(g.correlation_limit)}`}</p>`;
  const support=g.status!=='conditional'?'':`<p><strong>Most likely β · ${rate(g.beta_per_s)} 1/s</strong>
   <br>Likelihood support · ${range(g.support_per_s)} 1/s
   <br>With twice the noise · ${range(g.double_sigma_support_per_s)} 1/s</p>
   <p class="small">Shifting equilibrium by −σ and +σ gives ${g.zero_checks.map(v=>rate(v.beta_per_s)).join(' and ')} 1/s.
   <br>Fitted angular frequency ${cp(g.damped_rad_s)} rad/s · converged · ${g.profile_points} profile points</p>`;
  return `<div><strong>Rows ${g.start}–${g.stop-1} · ${esc(g.status)}</strong>
   ${g.observations==null?'':` · ${g.observations} observations over ${cp(g.elapsed_s)} s`}
   ${check}${support}${residual}<p>${esc(g.reason)}</p></div>`;
 }).join('');
 return `${heading}${note}<p class="small">Assume independent Gaussian displacement errors with σ set to the ruler uncertainty
   (${cp(d.sigma_mm)} mm). At each decay rate, refit frequency, amplitude and phase on the same observations.
   The range keeps rates with at least one eighth of the best likelihood. It has no confidence level.</p>
   ${runs}<p class="small">${d.run_count>d.runs.length?'Showing the first '+d.runs.length+' stretches. ':''}The ZIP records the solver checks, profile and residuals where available.</p>`;
}
function historyForce(d){
 if(!d)return '';
 const title=`<h4>Fluid history force · ${esc(d.status)}</h4><p>${esc(d.reason)}</p>`;
 if(!d.runs.length)return title;
 const fmt=v=>Number(v.toPrecision(5)).toString();
 const force=(label,f)=>{
  const result=f.mean_N==null?'':`<br>Mean · ${fmt(1000*f.mean_N)} mN
   · sensitivity ${f.range_N.map(v=>fmt(1000*v)).join(' to ')} mN${f.status==='ambiguous'?' · direction unresolved':''}`;
  const coefficient=f.coefficient==null?'':`<br>Sphere coefficient · ${fmt(f.coefficient)} kg/√s
   (${f.coefficient_range.map(fmt).join(' to ')} kg/√s)
   · Re ${f.reynolds_range.map(fmt).join(' to ')} · limit below ${fmt(f.re_limit)}`;
  const carry=f.carry_limit_mm==null?'':`<br>Earlier memory remaining at the first turn · up to ${fmt(f.carry_limit_mm)} mm`;
  return `<p><strong>${label} · ${esc(f.status)}</strong>${result}${coefficient}${carry}<br>${esc(f.reason)}</p>`;
 };
 return title+`<p class="small">${esc(d.scope)} Hold rows ${d.hold_start}–${d.hold_stop-1} · release row ${d.release_row}</p>`+
  d.runs.map(g=>`<div>Rows ${g.start}–${g.stop-1} · ${cp(g.elapsed_s)} s
   ${force('Exponential velocity memory',g.exponential)}${force('Sphere acceleration history',g.sphere)}</div>`).join('');
}
function historyDamping(d){
 if(!d)return '';
 const heading=`<h4>History-dependent damping · ${esc(d.status)}</h4>`;
 const note=d.status==='conflict'?callout('Check the stretches separately',d.reason,'warn'):`<p>${esc(d.reason)}</p>`;
 if(!d.runs.length)return heading+note;
 const runs=d.runs.map(g=>{
  const m=g.memory,check=g.history_check;
  const baseline=g.linear_rms_mm==null?'':`<p>Linear refit RMS · ${cp(g.linear_rms_mm)} mm</p>`;
  const fit=m?`<p class="small">${m.converged?'Converged':'Did not converge'} · ${m.starts.length} solver starts
   ${m.residual_rms_mm==null?'':`<br>Memory fit RMS · ${cp(m.residual_rms_mm)} mm · AICc improvement ${num(g.aicc_gain,1)}`}
   ${m.condition==null?'':` · scaled condition ${cp(m.condition)}`}</p>`:'';
  const prior=check?`<p class="small">At the first turn, fitted memory ${cp(m.initial_memory_mm)} mm
   · from earlier motion ${cp(check.from_motion_mm)} mm · allowed difference ${cp(check.allowance_mm)} mm</p>`:'';
  const estimate=g.status==='conditional'?`<p><strong>Relaxation time τ · ${cp(g.tau_s)} s</strong>
   <br>Sensitivity ${g.tau_range_s.map(cp).join(' to ')} s
   <br>Memory coupling g · ${cp(g.coupling_per_s2)} 1/s² · sensitivity ${g.coupling_range_per_s2.map(cp).join(' to ')} 1/s²</p>`:'';
  return `<div><strong>Rows ${g.start}–${g.stop-1} · ${esc(g.status)}</strong>
   ${g.history_s==null?'':` · ${g.observations} observations · ${cp(g.history_s)} s of prior motion and hold`}
   ${baseline}${fit}${estimate}${prior}<p>${esc(g.reason)}</p></div>`;
 }).join('');
 return `${heading}${note}<p class="small">Check whether the effect of earlier velocity fades over time.
  Both models use the same signed ruler rows. The memory fit starts with free position, velocity and memory.
  It checks that state against motion from the hold at rows ${d.hold_start}–${d.hold_stop-1}.
  Earlier memory is assumed bounded by twice the observed excursion.</p>
  ${runs}<p class="small">Sensitivity ranges have no confidence level. This comparison cannot establish viscosity.
  ${d.run_count>d.runs.length?'Showing the first '+d.runs.length+' stretches. ':''}The ZIP includes solver checks and residuals.</p>`;
}
function nonlinearDamping(d){
 if(!d)return '';
 const heading=`<h4>Nonlinear damping · ${esc(d.status)}</h4>`;
 const note=d.status==='conflict'?callout('Keep the estimates separate',d.reason,'warn'):`<p>${esc(d.reason)}</p>`;
 if(!d.runs.length)return heading+note;
 const fit=(label,v)=>{
  if(!v)return '';
  const details=[v.converged?'Converged':'Did not converge',
    v.evaluations!=null?v.evaluations+' evaluations':'',
    v.residual_rms_mm!=null?'RMS '+cp(v.residual_rms_mm)+' mm':'',
    v.condition!=null?'condition '+cp(v.condition):'',
    v.aicc!=null?'AICc '+num(v.aicc,1):''].filter(Boolean);
  return `<p class="small"><strong>${label} · ${v.parameters} parameters</strong><br>${esc(details.join(' · '))}</p>`;
 };
 const runs=d.runs.map(g=>{
  const support=g.elapsed_s==null?'':` · ${g.observations} observations over ${cp(g.elapsed_s)} s`;
  const gain=g.aicc_gain==null?'':`<p>RMS improvement ${cp(g.rms_gain_mm)} mm · AICc improvement ${num(g.aicc_gain,1)}</p>`;
  const q=g.quadratic;
  const estimate=g.status==='conditional'?`<p><strong>Quadratic drag per unit mass q · ${cp(q.q_per_m)} 1/m</strong>
   <br>Sensitivity ${g.q_range_per_m.map(cp).join(' to ')} 1/m
   <br>Quadratic coefficient ${cp(g.quadratic_kg_per_m)} kg/m · sensitivity ${g.quadratic_range_kg_per_m.map(cp).join(' to ')} kg/m
   <br>Linear component β · ${cp(q.beta_per_s)} ± ${cp(q.beta_sensitivity_per_s)} 1/s</p>`:'';
  return `<div><strong>Rows ${g.start}–${g.stop-1} · ${esc(g.status)}</strong>${support}
    ${fit('Linear refit',g.linear)}${fit('Linear plus quadratic',q)}${gain}${estimate}<p>${esc(g.reason)}</p></div>`;
 }).join('');
 return `${heading}${note}<p class="small">Compare linear loss with added drag opposing motion in proportion to speed squared.
  Both fits use the same ruler observations. AICc penalizes the extra parameter.</p>
  ${runs}<p class="small">Sensitivity assumes constant stiffness and effective inertia. It has no confidence level.
  Drag alone cannot determine viscosity. ${d.run_count>d.runs.length?'Showing the first '+d.runs.length+' stretches. ':''}The manifest retains the fit checks and displacement residuals.</p>`;
}
function returnPlot(p){
 if(!p)return '';
 const top=Math.max(...p.observed,...p.single,...p.double),bottom=Math.min(0,...p.observed,...p.single,...p.double);
 const x=i=>6+388*p.seconds[i]/p.seconds.at(-1),y=v=>5+112*(top-v)/(top-bottom);
 const line=values=>values.map((v,i)=>x(i).toFixed(2)+','+y(v).toFixed(2)).join(' ');
 return `<figure style="margin:8px 0;max-width:460px">
  <svg role="img" aria-label="Magnetic return and one-rate and two-rate fits" viewBox="0 0 400 125" style="display:block;width:100%">
   <path d="M6 ${y(0)}H394" stroke="currentColor" opacity=".3"/>
   <polyline points="${line(p.single)}" fill="none" stroke="currentColor" stroke-width="1.5" stroke-dasharray="5 4"/>
   <polyline points="${line(p.double)}" fill="none" stroke="#07817d" stroke-width="3"/>
   ${p.observed.map((v,i)=>`<circle cx="${x(i)}" cy="${y(v)}" r="1.25" fill="currentColor"/>`).join('')}
  </svg>
  <div class="small row-between"><span>Release · 0 s</span><span>${cp(p.seconds.at(-1))} s</span></div>
  <figcaption class="small">Fraction of held signal · dots show observations · dashed line uses one rate · solid line uses two</figcaption>
 </figure>`;
}
function viscosityBehavior(d){
 const v=d?.interpretation;
 if(!v)return '';
 const f=d.fluid,law=f?.rheology,m=d.motion;
 const fmt=v=>Number(v.toPrecision(5)).toString();
 const range=pair=>pair.map(fmt).join(' to ');
 const title=({newtonian:'Newtonian reference',apparent:'Apparent viscosity · model dependent',
  unknown:'Flow behavior · unknown',withheld:'Flow behavior · withheld'})[v.status];
 let body=`<h4>${esc(title)}</h4><p>${esc(v.reason)}</p>`;
 if(!law)return body;
 if(v.dynamic_cP!=null){
  body+=`<p><strong>${v.status==='apparent'?'Apparent μ':'Reference μ'} · ${fmt(v.dynamic_cP)} cP</strong>
   (${fmt(v.dynamic_Pa_s)} Pa·s) at ${cp(v.temperature_C)} °C · sensitivity ${range(v.dynamic_range_cP)} cP<br>
   Kinematic equivalent · ${fmt(v.kinematic_cSt)} cSt (${fmt(v.kinematic_m2_s)} m²/s)
   · sensitivity ${range(v.kinematic_range_cSt)} cSt</p>`;
 }
 if(v.rate_proxy_per_s!=null){
  body+=`<p>Rate proxy U/a · ${fmt(v.rate_proxy_per_s)} 1/s (${range(v.rate_range_per_s)} 1/s)<br>
   Speed ${fmt(m.speed_m_s)} m/s · sphere diameter ${cp(m.diameter_mm)} mm · rows ${v.start}–${v.stop-1}.
   ${esc(v.proxy)}</p>`;
 }
 return body+`<p class="small">Documented range · ${fmt(law.rate_min_s)} to ${fmt(law.rate_max_s)} 1/s
  · probe pair ${f.temperature_pair_C.map(cp).join(' and ')} °C<br>
  ${law.law==='rate_dependent'?`Reference rate ${fmt(law.reference_rate_s)} 1/s · n ${fmt(law.index)} · τ ${fmt(law.tau_s)} s
  ${v.response?' · '+esc(v.response):''}<br>`:'Newtonian within the documented range.<br>'}
  Flow evidence · ${esc(law.evidence)}</p>`;
}
function fluidConsistency(d){
 if(!d)return '';
 const f=d.fluid,m=d.motion;
 const range=pair=>pair.map(cp).join(' – ');
 return `<h4>Sphere Reynolds number · ${esc(d.status)}</h4>
  ${d.reynolds==null?`<p>${esc(d.reason)}</p>`:`<p><strong>Re ${cp(d.reynolds)}</strong> · dimensionless · sensitivity ${range(d.reynolds_range)}</p>
  <p class="small">Re = ρ U D / μ = U D / ν. Sphere diameter ${cp(m.diameter_mm)} ± ${cp(m.diameter_u_mm)} mm.
  Signed ruler speed ${cp(m.speed_m_s)} m/s (${range(m.speed_range_m_s)} m/s).
  ${esc(m.method)}. Release rows ${m.start}–${m.stop-1}. Full recording ${cp(m.saved_full_trace_m_s)} m/s.</p>`}
  ${f?`<p><strong>Viscosity units · ${esc(f.basis)}</strong> at ${cp(f.temperature_C)} °C
  ${f.rheology?.law==='rate_dependent'?` · input at ${cp(f.rheology.reference_rate_s)} 1/s`:''}</p>
  <p>Dynamic μ · ${cp(f.dynamic_cP)} ± ${cp(f.dynamic_u_cP)} cP (${cp(f.dynamic_Pa_s)} Pa·s)<br>
  Kinematic ν · ${cp(f.kinematic_cSt)} cSt (${cp(f.kinematic_m2_s)} m²/s) · sensitivity ${range(f.kinematic_range_cSt)} cSt</p>
  <p class="small">Independent density ${cp(f.density_kg_m3)} ± ${cp(f.density_u_kg_m3)} kg/m³.
  ${f.campaign?`Reference ${esc(f.reference)} at ${cp(f.reference_C)} °C · batch ${esc(f.batch)}.`:
   `Model ${esc(f.model_revision)} · indicative error only.`} ${esc(d.assumption)}</p>`:''}`;
}

function sphereDrag(d){
 if(!d)return '';
 const b=d.benchmark,t=d.unsteady;
 const range=pair=>pair.map(cp).join(' – ');
 const label={below:'below limit',outside:'outside limit',ambiguous:'crosses limit',unresolved:'unresolved'};
 const heading=`<h4>Sphere drag comparison · ${esc(d.status)}</h4>`;
 if(!b)return heading+`<p>${esc(d.reason)}</p>`;
 return heading+`<p>${esc(d.reason)}</p>
  <p class="small">Stokes screens · Re &lt; ${cp(d.limits.stokes_re_below)} (${label[d.low_re_screen]}) ·
  α &lt; ${cp(d.limits.alpha_below)} (${label[t.status]})<br>
  ${t.alpha==null?esc(t.reason):`Unsteady parameter α = ${cp(t.alpha)} (${range(t.alpha_range)}) ·
  signed ruler rows ${t.start}–${t.stop-1} · ${cp(t.omega_rad_s)} rad/s`}</p>
  <p><strong>${esc(d.correlation)} · ${cp(b.factor)}× Stokes</strong> (${range(b.factor_range)}×)<br>
  Finite-Re magnitude · ${cp(b.finite_N)} N (${range(b.finite_range_N)} N)<br>
  Stokes reference · ${cp(b.stokes_reference_N)} N (${range(b.stokes_reference_range_N)} N)</p>
  <p class="small">Comparison through Re ${cp(d.limits.finite_re_max)}. ${esc(d.scope)}
  Ranges show input sensitivity. No wall, rod or history correction is included.</p>`;
}

function vesselConfinement(d){
 if(!d)return '';
 const heading=`<h4>Vessel confinement · ${esc(d.status)}</h4><p>${esc(d.reason)}</p>`;
 if(!d.observed)return heading;
 const range=pair=>pair.map(cp).join(' to ');
 const gap=g=>`${cp(g.min_mm)} mm (${range(g.range_mm)} mm)${g.row==null?'':' · row '+g.row}`;
 const all=d.observed,post=d.post_release,t=d.tube;
 return heading+`<p><strong>Sphere / vessel diameter · ${cp(d.ratio)}</strong> (${range(d.ratio_range)})<br>
  M2 isolation check for diameter ratio alone · ${esc(d.m2_ratio_screen)} (requires &lt; ${cp(d.limits.m2_below)})</p>
  <p>Minimum gaps across rows ${all.start}–${all.stop-1}<br>
  Sidewall · ${gap(d.wall)}<br>Inside bottom · ${gap(all.bottom)}<br>Free surface · ${gap(all.surface)}</p>
  <p class="small">From release row ${post.start} · bottom ${gap(post.bottom)}<br>
  Free surface · ${gap(post.surface)}<br>Remaining travel within setup limits · ${cp(d.travel_margin_mm)} mm
  (${range(d.travel_margin_range_mm)} mm). Ranges show input sensitivity.</p>
  <p><strong>Sidewall factor · ${t.factor==null?'withheld':`${cp(t.factor)}× (${range(t.factor_range)}×)`}</strong>
  ${esc(t.reason)}</p>
  <p class="small">${esc(d.scope)} No correction applied to the isolated sphere comparison.</p>`;
}

function buoyancyReview(d){
 if(!d)return '';
 const heading=`<h4>Buoyancy and added mass · ${esc(d.status)}</h4><p>${esc(d.reason)}</p>`;
 if(!d.static)return heading;
 const s=d.static,f=d.sample,a=d.added,t=d.timing;
 const range=(pair,k)=>pair.map(v=>cp(v*k)).join(' to ');
 const quantity=(q,unit,k=1)=>`${cp(q.value*k)} ${unit} (${range(q.range,k)} ${unit})`;
 return heading+`<p class="small">Independent density ${cp(f.density_kg_m3)} ± ${cp(f.density_u_kg_m3)} kg/m³
  at ${cp(f.temperature_C)} °C · sphere diameter ${cp(d.diameter_mm)} ± ${cp(d.diameter_u_mm)} mm.
  Forces are positive down. Ranges show input sensitivity.</p>
  <p>Measured moving mass · ${quantity(s.moving_kg,'g',1000)}<br>
  Displaced fluid mass · ${quantity(s.displaced_kg,'g',1000)}<br>
  Assembly weight · ${quantity(s.weight_N,'N')}<br>
  Sphere buoyancy · ${quantity(s.buoyancy_N,'N')}<br>
  <strong>Static load · ${quantity(s.downward_load_N,'N')}</strong></p>
  ${a?`<p>Ideal added mass · ${quantity(a.added_kg,'g',1000)} at coefficient ${cp(a.coefficient)}<br>
  Effective mass · ${quantity(a.effective_kg,'g',1000)}</p>
  <p class="small">${esc(a.model)} Varying the twin scale from 0 to 2 gives ${range(a.effective_sweep_kg,1000)} g including input sensitivity.</p>
  <p>${t.implied_kg?`Ruler timing · ${quantity(t.implied_kg,'g',1000)} · rows ${t.start}–${t.stop-1}<br>`:''}${esc(t.reason)}</p>`:
  `<p>Added inertia withheld. ${esc(d.added_reason||'Resolve static balance first.')}</p>`}
  <p class="small">${esc(d.scope)}</p>`;
}

function restoringForce(d){
 if(!d)return '';
 const heading=`<h4>Restoring force · ${esc(d.status)}</h4><p>${esc(d.reason)}</p>`;
 if(d.status!=='conditional')return heading;
 const fmt=v=>Number(v.toPrecision(6)).toString();
 const range=pair=>pair.map(fmt).join(' to ');
 const point=p=>`Row ${p.row} · ${fmt(p.displacement_mm)} mm · <strong>${fmt(p.restoring_N)} N</strong>
  (linear ${fmt(p.restoring_linear_N)} N, cubic ${fmt(p.restoring_cubic_N)} N)<br>
  Force sensitivity · ${range([p.restoring_low_N,p.restoring_high_N])} N · Tangent stiffness ${fmt(p.tangent_N_m)} N/m`;
 return heading+`<p>${esc(d.scope)} Small-displacement stiffness · ${fmt(d.stiffness_N_m.value)} N/m
  (${range(d.stiffness_N_m.range)} N/m)</p>`+d.runs.map(g=>`<p><strong>Rows ${g.start}–${g.stop-1} · ${esc(g.response)}</strong><br>
  ${point(g.minimum)}<br>${point(g.maximum)}</p>
  <p class="small">Tangent stiffness across ${range(g.checked_mm)} mm including sensitivity · ${range(g.tangent_range_N_m)} N/m.
  Row values are available in the refined ZIP.</p>`).join('');
}
function springTension(d){
 if(!d)return '';
 const heading=`<h4>Spring extension and tension · ${esc(d.status)}</h4><p>${esc(d.reason)}</p>`;
 if(!d.static_extension_mm)return heading;
 const range=pair=>pair.map(cp).join(' to ');
 const q=(v,unit)=>`${cp(v.value)} ${unit} (${range(v.range)} ${unit})`;
 const point=(p,label)=>`${label} at row ${p.row} · ${cp(p.displacement_mm)} mm from equilibrium<br>
  Extension · ${q(p.extension_mm,'mm')} · Tension demand · ${q(p.demand_N,'N')}`;
 const span=(v,label)=>`<p><strong>${label} · ${esc(v.status)}</strong><br>
  ${point(v.minimum,'Minimum')}<br>${point(v.maximum,'Maximum')}</p>
  <p class="small">Rows with possible slack · ${v.ambiguous_rows} · Nonpositive throughout sensitivity · ${v.conflict_rows}
  · Outside shared span · ${v.outside_span_rows}</p>`;
 return heading+`<p>Stiffness · ${q(d.stiffness_N_m,'N/m')} · Sphere-only static load · ${q(d.static_load_N,'N')}<br>
  <strong>Predicted static extension · ${q(d.static_extension_mm,'mm')}</strong></p>
  <p class="small">Loading and unloading share ${range(d.calibration.common_mm)} mm.
  ${d.static_in_span?'':'Static extension falls outside the shared calibration range. '}
  Ranges show input sensitivity. ${esc(d.scope)}</p>
  ${span(d.observed,'Full recording')}${span(d.post_release,'After release')}
  <p class="small">A negative demand indicates a failed tension-only assumption. See processed.csv for every row.</p>`;
}

function relaxationReview(d){
 if(!d)return '';
 const heading=`<h4>Overdamped relaxation · ${esc(d.status)}</h4>`;
 const note=d.status==='conflict'?callout('Keep the fits separate',d.reason,'warn'):`<p>${esc(d.reason)}</p>`;
 if(!d.magnetic)return heading+note;
 const range=v=>v.map(cp).join(' to ');
 const fit=(name,g)=>{
  const f=g[g.selected];
  const summary=[['single','One rate'],['critical','Repeated root'],['double','Two rates']]
   .filter(([k])=>g[k]?.residual_rms!=null).map(([k,label])=>label+' '+cp(g[k].residual_rms)).join(' · ');
  const rate=(label,key)=>`<br>${label} · ${cp(f[key+'_per_s'])} 1/s · sensitivity ${range(f[key+'_range_per_s'])} 1/s`;
  const rates=f?`<p>${g.selected==='double'?'Two rates':'Single rate'} · converged · scaled condition ${cp(f.condition)}
   ${rate(g.selected==='double'?'Slow rate':'Return rate','slow')}${g.selected==='double'?rate('Fast rate','fast'):''}
   <br>Residual correlation at lag one · ${cp(f.residual_lag1)}</p>`:'';
  const physical=g.status==='conditional'?`<p><strong>Total linear damping · ${cp(g.coefficient_N_s_m)} N·s/m</strong>
   <br>Sensitivity ${range(g.coefficient_range_N_s_m)} N·s/m
   <br>Damping ratio ζ · ${cp(g.damping_ratio)} · sensitivity ${range(g.ratio_range)}
   <br>Implied inertia · ${cp(g.implied_mass_kg)} kg · sensitivity ${range(g.mass_range_kg)} kg</p>`:'';
  return `<div><strong>${name} · ${esc(g.status)}</strong>
   <p>${esc(g.reason)}</p>${summary?`<p class="small">Residual RMS in ${esc(g.unit)}<br>${esc(summary)}</p>`:''}
   ${rates}${physical}</div>`;
 };
 const tail=d.magnetic.original_tail_rms==null?'':`<p class="small">From row ${d.tail_start} · original tail RMS ${cp(d.magnetic.original_tail_rms)}
   ${d.magnetic.selected?' · full model on those rows '+cp(d.magnetic[d.magnetic.selected].tail_rms):''} in hold fraction</p>`;
 return `${heading}${note}<p class="small">${d.simulated?'Simulated input. ':''}Rows ${d.start}–${d.stop-1} · ${d.observations} samples over ${cp(d.elapsed_s)} s
   <br>Observed 80% to 40% drop · ${cp(d.drop_s)} s${d.magnetic.fitted_drop_s==null?'':' · fitted '+cp(d.magnetic.fitted_drop_s)+' s'}</p>
   ${fit('Magnetic return',d.magnetic)}${returnPlot(d.plot)}${tail}${fit('Signed ruler',d.mechanical)}
   <p class="small">Compare one rate, coincident rates and two distinct rates from release. Initial speed is free.
   Only the signed ruler can support a mechanical estimate. Sensitivity ranges have no confidence level.
   The ZIP retains fit checks and residuals. No viscosity is inferred.</p>`;
}
function methodSelection(r){
 const d=r.selection,refined=d.mode==='advanced',clock=d.clock;
 const selected=d.candidates.find(c=>c.status==='selected');
 const quantities=c=>[
  c.frequency_hz!=null?cp(c.frequency_hz)+' Hz':'',
  c.drop_s!=null?cp(c.drop_s)+' s from 80% to 40%':'',
  c.rate_per_s!=null?cp(c.rate_per_s)+' /s magnetic loss':''
 ].filter(Boolean).join(' · ');
 const title=selected?selected.method+' · '+quantities(selected):'No single method selected';
 const comparison=d.candidates.map(c=>{
  const stats=[
   quantities(c),
   c.coverage!=null?num(100*c.coverage,1)+'% in path':'',
   c.max_shape_rms!=null?'Largest swing shape RMS '+cp(100*c.max_shape_rms)+'%':'',
   c.half_peaks_hz?'Half peaks '+c.half_peaks_hz.map(cp).join(' and ')+' Hz':'',
   c.sensitivity_hz!=null?'Timing sensitivity '+cp(c.sensitivity_hz)+' Hz':'',
   c.envelope_per_s!=null?'Local envelope '+cp(c.envelope_per_s)+' /s':'',
   c.converged!=null?(c.converged?'Converged':'Did not converge')+' in '+c.evaluations+' evaluations':'',
   c.residual_fraction!=null?'Residual RMS '+cp(100*c.residual_fraction)+'% of span · lag-one correlation '+num(c.residual_lag1,3):'',
   c.condition!=null?'Scaled condition number '+cp(c.condition):'',
   c.rate_se!=null?'Rate standard error '+cp(c.rate_se)+' /s':'',
   c.frequency_se_hz!=null?'Frequency standard error '+cp(c.frequency_se_hz)+' Hz':''
  ].filter(Boolean).join(' · ');
  return `<li style="margin-bottom:10px"><strong>${esc(c.method)} · ${esc(c.status)}</strong>
   <br>${esc(c.reason)}${stats?'<br><span class="small muted">'+esc(stats)+'</span>':''}</li>`;
 }).join('');
 const path={weighted:'signed hold fraction',pca:'principal component',axis:'exploratory axis',
             quadratic:'three-reference curve',unavailable:'none'}[d.coordinate];
 const drag=r.nonlinear_damping?.status==='ready';
 const memory=r.history_damping?.status==='ready';
 const likelihood=r.likelihood?.status==='ready';
 const methods=['drag',r.nonlinear_inverse?.status==='ready'&&'spring',memory&&'memory',likelihood&&'decay'].filter(Boolean);
 const labels=methods.length>1?methods.slice(0,-1).join(', ')+' and '+methods.at(-1):methods[0];
 const action=r.relaxation?.status==='ready'?'Refine exponential tail and compare return rates':
   d.refinement?'Refine with '+esc(d.refinement.toLowerCase())+(drag?' and compare '+labels:''):'Compare '+labels;
 const fit=(d.refinement||drag)&&!refined&&!r.quick_id?
   button(action,'refine-signal','outline','data-quick="'+r.review_id+'"'):'';
 return `<section class="method-selection">
  <h3>${refined?'Advanced':'Quick'} magnetic analysis</h3>
  ${callout(title,d.reason,selected?'':'warn')}
  <p class="small">Diagnostic only. These estimates cannot establish mechanical damping or viscosity.</p>
  <details class="details advanced-only" ${refined||r.quick_id?'open':''}><summary>Compare methods and assumptions</summary>
   <div class="details-body"><p>${esc(d.regime)} · ${esc(path)}${d.rms_snr!=null?' · signal SD / noise '+cp(d.rms_snr):''}</p>
   ${clock?`<p>Comparison rows ${d.start}–${d.stop-1} · ${cp(clock.mean_tick_s*1000)} ms mean spacing ·
      ${num(100*clock.jitter,2)}% maximum spacing deviation · ${clock.regular?'regular':'irregular'} clock</p>`:''}
   <ul style="padding-left:18px">${comparison}</ul>
   ${relaxationReview(r.relaxation)}
   ${turnTiming(r.turn_timing)}
   ${frequencyDomain(r.frequency_domain)}
   ${logDecrement(r.log_decrement)}
   ${robustEnvelope(r.robust_envelope)}
   ${magneticWinding(r.magnetic_winding)}
   ${fluidConsistency(r.fluid_consistency)}
   ${viscosityBehavior(r.fluid_consistency)}
   ${sphereDrag(r.sphere_drag)}
   ${vesselConfinement(r.confinement)}
   ${buoyancyReview(r.buoyancy)}
   ${springTension(r.spring_tension)}
   ${linearDamping(r.linear_damping)}
   ${weakForm(r.weak_form)}
   ${energyLoss(r.energy_loss)}
   ${mechanicalLoss(r.mechanical_loss)}
   ${nonlinearDamping(r.nonlinear_damping)}
   ${historyDamping(r.history_damping)}
   ${historyForce(r.history_force)}
   ${forceBalance(r.force_balance)}
   ${physicalUncertainty(r.physical_uncertainty)}
   ${inverseIdentifiability(r.inverse_identifiability)}
   ${decayLikelihood(r.likelihood)}
   ${nonlinearInverse(r.nonlinear_inverse)}
   ${restoringForce(r.restoring_force)}
   ${m2FrequencyComparison(d.m2_spectral)}
   ${topologyComparison(d.mathlab_topology)}
   ${knnComparison(d.mathlab_knn)}
   ${directEnergyInputs(d.direct_energy)}
   <p class="small">Magnetic fits use a decaying oscillation or compare returns to a measured equilibrium.
   Sensitivity and local standard errors describe this model and interval only. Rejected estimates are shown for comparison.</p>
   ${fit}</div>
  </details></section>`;
}
async function inspectPreprocessing(b,refine){
 const panel=b.nextElementSibling,path=b.dataset.source;
 const query=refine?'?refine='+encodeURIComponent(refine):'';
 const control=panel.querySelector('[data-act="refine-signal"]');
 b.disabled=true;
 if(refine){control.disabled=true;control.textContent='Checking the fit…'}
 else panel.textContent='Checking the original observations…';
 const r=await run(()=>api(path+query));
 b.disabled=false;
 if(!r&&refine){control.disabled=false;control.textContent='Retry refinement';return}
 if(!r){panel.textContent='Review unavailable. Check the source and retry.';return}
 const m=r.representation;
 const label={weighted:'Noise-weighted XYZ',pca:'Robust principal component',axis:'Exploratory axis '+m.axis,unavailable:'No reliable projection'}[m.selected];
 const flags=Object.entries(r.flag_counts).map(([name,n])=>esc(name.replaceAll('_',' ').toLowerCase())+' · '+n);
 const spans=r.intervals.map(g=>`<li>${esc(g.stage.replaceAll('_',' '))} · rows ${g.start}–${g.stop-1} · ${num(g.span_s,3)} s</li>`);
 const caution=r.complete===false?'Incomplete recording. ':r.restriction?r.restriction+' ':'';
 panel.innerHTML=`<h3>${esc(label)} · ${esc(m.units)}</h3>
  ${callout('Read-only preprocessing',caution+r.displacement_status+' Trial decisions stay unchanged.',caution||r.unavailable?'warn':'')}
  ${!r.archive||r.evidence?.derived?historicalEvidence(r.evidence):''}
  <p><b>${r.rows} rows</b> · ${r.retained} kept · ${r.reconstructed} reconstructed · ${r.unavailable} unavailable · ${r.timing_breaks} timing breaks</p>
  ${processedPlot(r.bins)}
  <p class="small">${r.release_row==null?'Release unresolved. Review the release before interpreting stages.':'Release row '+r.release_row+' · '+esc(r.release_source)} ${m.selected==='weighted'?'':'No usable reference pair. The signal is relative to its median.'}</p>
  <p>${r.reliable} rows in ${r.interval_count} continuous stretches of at least five retained vectors. Reconstructed rows are excluded.</p>
  ${methodSelection(r)}
  ${recoveryPanel(r.recovery)}
  <details><summary>Intervals, faults and processing choices</summary>
   <ul>${spans.join('')}</ul>${r.interval_count>12?'All intervals are included in the download.':''}
   <p>Flags · ${flags.join(', ')||'none'}</p>
   <p>XYZ noise · ${r.noise.sd_counts.map(v=>num(v,2)).join(', ')} counts · ${esc(r.noise.source)}</p>
   <p>Drift · ${r.drift.counts_per_s?r.drift.counts_per_s.map(v=>num(v,3)).join(', ')+' counts/s. ':''}${esc(r.drift.reason)}</p>
   <p>Robust PCA · ${num(100*m.pca_fraction,1)}% of weighted variance. Three-point curve · ${typeof m.quadratic==='string'?esc(m.quadratic):m.quadratic.in_path_rows+' compatible rows.'}</p>
   <p>Filter comparison · ${r.filtered} rows. Trend comparison · ${r.detrended} rows. The plot uses the unfiltered signal. See the CSV for separate candidate columns.</p>
   <p class="small" style="overflow-wrap:anywhere">Source SHA-256 · ${esc(r.raw_sha256)}</p>
  </details>
  <p><a class="btn btn-outline" download href="/api${esc(path+query)}${refine?'&amp;':'?'}download=${r.review_id}">Download original, processed CSV and manifest</a></p>`;
 b.textContent='Refresh signal quality';
}
function v5Review(v){
 if(!v)return '';
 if(v.unavailable)return callout('V5 magnetic diagnostic unavailable',[v.unavailable,...(v.warnings||[])].join(' '),'warn');
 const rows='Rows '+v.start+'–'+(v.stop-1)+' · V5 onset row '+v.v5_release_row+' · '+unit(v.sample_rate_hz,'Hz sampling',2);
 const estimates='Period '+unit(v.period_s,'s',4)+' · frequency '+unit(v.frequency_hz,'Hz',4)+
   ' · magnetic decay index D '+unit(v.magnetic_decay_index_per_s,'/s',4)+' · E5 '+unit(v.E5_signal_s,'s',4);
 const repairs=Object.entries(v.repair_rows).filter(([,ids])=>ids.length).map(([axis,ids])=>axis.toUpperCase()+' rows '+ids.join(', '));
 return `<details class="details"><summary>V5 magnetic diagnostics</summary>
  <div class="details-body"><p>${esc(rows)}</p><p>${esc(estimates)}</p>
  <p class="small">V5 checks up to 50 preceding hold samples. Its local onset leaves the selected release unchanged.
  E5 integrates the squared normalized magnetic signal over the first five seconds.
  D and E5 cannot establish mechanical damping, energy or viscosity.</p>
  ${repairs.length?'<p>V5 signal repairs · '+esc(repairs.join(' · '))+'</p>':''}
  ${v.warnings.length?callout('V5 warnings',v.warnings.join(' '),'warn'):''}</div></details>`;
}
function v6Requirements(d){
 if(!d)return '';
 const list=items=>'<ul>'+items.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul>';
 return `<h4>${d.inverse_ready?'V6 comparison inputs ready':'V6 comparison withheld'}</h4>
  ${d.observed_seconds==null?'':'<p>Observed after onset · '+unit(d.observed_seconds,'s',3)+'</p>'}
  ${d.inverse_ready?'':list(d.inverse_blockers)}
  <h4>${d.reference_inputs_ready?'Reference input checks passed':'Reference use withheld'}</h4>
  ${d.inverse_ready?'':'<p>The comparison requirements also apply to reference use.</p>'}
  ${d.additional_reference_blockers.length?list(d.additional_reference_blockers):''}
  <p class="small">This check runs no simulation, saves no reference and cannot approve a calibration.</p>`;
}
function v6Review(v){
 if(!v)return '';
 if(v.unavailable)return callout('V6 magnetic preparation unavailable',[v.unavailable,...(v.warnings||[])].join(' '),'warn');
 const repairs=Object.entries(v.repair_rows).filter(([,ids])=>ids.length).map(([axis,ids])=>axis.toUpperCase()+' rows '+ids.join(', '));
 return `<details class="details"><summary>V6 magnetic preparation</summary>
  <div class="details-body"><p>Rows ${v.start}–${v.stop-1} · V6 onset row ${v.v6_release_row} · ${unit(v.sample_rate_hz,'Hz sampling',2)}</p>
  <p>Measured hold ${unit(v.stretch_mm,'mm',3)} · signal-to-noise ratio ${cp(v.stretch_snr)} · period ${unit(v.period_s,'s',4)} · frequency ${unit(v.frequency_hz,'Hz',4)}</p>
  <p>Magnetic decay index D ${unit(v.magnetic_decay_index_per_s,'/s',4)} · E5 ${unit(v.E5_signal_s,'s',4)} · settling time ${unit(v.settle5pct_s,'s',3)}</p>
  <p>Final offset ${cp(100*v.late_offset_normalized)}% of hold · final two-second spread ${cp(100*v.tail_robust_peak_to_peak)}% of hold</p>
  <p class="small">${esc(v.model_version)} · The V6 onset is local to this comparison. RAW1 provides no paired start and end temperatures. Viscosity and calibration remain unavailable.</p>
  ${v6Requirements(v.requirements)}
  ${repairs.length?'<p>V6 signal repairs · '+esc(repairs.join(' · '))+'</p>':''}
  ${v.warnings.length?callout('V6 warnings',v.warnings.join(' '),'warn'):''}</div></details>`;
}
async function reviewWorkflow(boot,rid){
 const r=await api('/raw/'+boot+'/'+rid+'/workflow'),w=r.workflow,s=w.sample,f=r.final4;
 const stages=r.marks.map(m=>{
   const a=m.reference,role=a?referenceLabels[a.role]:m.label==='CUE'?'Cue requested':m.label==='RELEASE'?'Manual release':m.label;
   return `<p>${esc(role)}${a?.distance_mm?' · '+cp(a.distance_mm)+' mm':''} · ${m.committed_rows} rows committed</p>`;
 }).join('');
 const diagnostics=f.unavailable?esc(f.unavailable):`Rows ${f.start}–${f.stop-1} · ${esc(f.model||'No model')} · period ${unit(f.period_s,'s',3)} · observed decay ${unit(f.observed_decay_index_per_s,'/s',3)} · ${esc(JSON.stringify(f.quality_flags??f.flags))}`;
 const key={boot_id:boot,recording_id:rid};
 modal('Recording review',`<h3>${esc(s.label)} · ${esc(w.apparatus.name)}</h3>
  <p>${w.placement?esc(w.placement.sensor_mount)+' mount · '+esc(w.placement.coordinate)+' · '+unit(w.placement.equilibrium_distance_mm,'mm')+' at rest · '+unit(w.placement.sensor_mm,'mm')+' radial offset':'No measured sensor placement in this recording.'}</p>
  <p>Recording ${rid} · boot ${boot} · ${r.rows} rows · ${unit(r.timing.fresh_xyz_hz,'Hz')} fresh</p>
  <p class="small">Density ${unit(s.density,'kg/m³')} · external temperature ${unit(s.temperature,'°C')} · planned stroke ${num(w.planned_mm)} mm</p>
  ${callout(r.session_complete?'Saved for diagnostic review':'Incomplete session','Viscosity remains unqualified. '+r.losses.join(' · '),r.losses.length?'warn':'')}
  <h3>${r.selected_row==null?'Release unresolved':`Release row ${r.selected_row} · ${esc(r.selected_source)}`}</h3>
  ${r.motion?`<p>Post-release XYZ peak to peak · ${refVector(r.motion.peak_to_peak)} counts · ${r.motion.fresh} of ${r.motion.rows} rows fresh</p>`:''}
  ${projectionPlot(r.projection)}
  ${r.rows?preprocessingPanel('/raw/'+boot+'/'+rid):''}
  <p class="small">FINAL4 magnetic diagnostic · ${diagnostics}</p>
  <div class="advanced-only">${v5Review(r.v5)}${v6Review(r.v6)}</div>
  <p class="small">Automatic check · ${esc(r.automatic)}. Review release to confirm or correct the event. Reopen Analyze and review after any correction.</p>
  <details open><summary>Recorded stages</summary>${stages||'<p>No operator marks. Review the saved trace manually.</p>'}</details>
  <p>Reference estimates · ${r.references.map(a=>esc(referenceSummary(a))).join(' · ')||'none'}</p>
  <div class="controls">${referenceButton(key)}${releaseButton(key)}<a class="btn btn-outline" download href="/api/raw/${boot}/${rid}/bundle">Evidence ZIP</a></div>`);
}
async function evidenceList(){
 const entries=await api('/raw/archives');
 const items=entries.map(r=>{
   const path='/api/raw/'+r.boot_id+'/'+r.recording_id;
   const args='data-boot="'+r.boot_id+'" data-rid="'+r.recording_id+'"';
   const link=(suffix,text)=>'<a class="btn btn-outline" href="'+path+'/bundle'+suffix+'" download>'+text+'</a>';
   return '<p>'+(r.sample?esc(r.sample)+' · ':'')+'Recording '+r.recording_id+' · boot '+r.boot_id+(r.sealed?' · Saved':' · Incomplete')+'</p><div class="controls">'+
      (r.sample?workflowButton(r):'')+
      (r.sealed?link('','Evidence ZIP'):button('Export verified prefix','raw-prefix','outline',args)+
       button('Report power loss and export','raw-power','outline',args))+
      (r.partial?link('?partial=true','Latest partial ZIP'):'')+(r.sealed?referenceButton(r)+releaseButton(r):'')+'</div>'+
      (r.partial?preprocessingPanel('/raw/'+r.boot_id+'/'+r.recording_id+'/prefix','Inspect latest interrupted prefix'):'');
 }).join('');
 modal('Raw evidence',info('Partial exports preserve committed samples only. Keep the board powered to resume a matching recording. Report power loss only if you observed it.')+(items||'<p>No local raw recordings.</p>'));
}
function rawPanel(){
 const st=S.status,r=st?.raw;
 if(!st?.connected&&r&&['LIVE','STOPPED'].includes(r.state))return '<p class="notice-inline">Transfer interrupted. Keep the board powered. Check the port before reconnecting to resume.</p>';
 if(!st?.connected||st.demo)return '<p class="small">Connect a RAW1-capable board to record without reference holds. Demo is separate.</p>';
 if(!r)return '<p class="small">This connection did not negotiate RAW1. Buffered capture and recovery remain available on legacy firmware.</p>';
 const pending=['LIVE','STOPPED'].includes(r.state);
 const disabled=st.status_stale||statusAge(st)>2;
 const id='Recording '+r.recording_id+' · boot '+r.boot_id;
 let text='Ready to record signed XYZ and sensor flags. No equilibrium or stretch required.';
 let controls='',detail='';
 if(r.active){
   text=id+' · '+num(r.saved,0)+' observations saved on this PC';
   detail=st.capture_message+' · '+r.retries+' transfer retries';
   if(r.plan)detail+=' · '+num(r.remaining_s,1)+' s remaining'+(r.post_active?' after mark':r.elapsed_s<r.plan.pre_s?' · building pre-release history':' · pre-release time reached');
   if(r.state==='LIVE')controls=button('Mark equilibrium','mark-eq','outline')+
     button('Mark + hold','mark-hold','outline')+button('Mark − hold','mark-negative','outline')+
     button('Mark release','mark-release','outline')+button('Stop and save','raw-stop','primary')+referenceButton(r);
 }else if(pending){
   text=id+(r.state==='LIVE'?' · Still recording on the board':' · Stopped on the board')+
     ' · '+num(r.produced-r.acknowledged,0)+' observations awaiting acknowledgement';
   detail='Keep the board powered. Resume on this PC to preserve the original sequence.';
   controls=button('Resume transfer','raw-resume','primary',disabled?'disabled':'');
 }else{
   if(r.state==='SAVED'){
     const stopped={DURATION:'Time limit reached',POST_MARK:'Post-mark time reached',ROW_LIMIT:'Row limit reached',STORAGE:'Storage limit reached',MANUAL:'Stopped by operator'};
     text=id+' · '+num(r.produced,0)+' observations · '+(r.reason==='USER'?(stopped[r.receipt?.host_stop_reason]||'Stopped'):
          r.reason==='FULL'?'Buffer filled. Recording stopped early.':'Sequence limit reached.');
     if(r.receipt){
       detail=r.receipt.invalid_rows+' invalid rows retained · '+r.receipt.timing_flags+' timing flags';
       if(r.receipt.loss_indicators?.length)detail+=' · Review '+r.receipt.loss_indicators.join(', ').replaceAll('_',' ').toLowerCase();
       controls='<a class="btn btn-outline" href="/api/raw/'+r.boot_id+'/'+r.recording_id+'/csv" download>Download raw CSV</a>'+
         '<a class="btn btn-outline" href="/api/raw/'+r.boot_id+'/'+r.recording_id+'/bundle" download>Evidence ZIP</a>'+referenceButton(r)+releaseButton(r);
       if(releaseSummary?.path===releasePath(r.boot_id,r.recording_id))detail+=' · '+releaseSummary.text;
       if(r.receipt.workflow){
         text= r.receipt.workflow.sample.label+' · '+text;
         controls=workflowButton(r)+controls+button('Repeat recording','flow-repeat','outline',st.busy||st.can_recover?'disabled':'');
       }
     }
   }
   if(st.can_recover)detail='Recover the previous buffered capture first.';
   detail+=(detail?' · ':'')+`Next run · ${capturePlan.duration_s} s max · ${capturePlan.pre_s} s before / ${capturePlan.post_s} s after${capturePlan.stop_after_mark?' · timed stop after manual mark':''}`;
   controls+=button('Guide a recording','flow-choose','primary',st.can_recover||st.busy?'disabled':'')+
      button('Recording limits','raw-options','outline')+button('Start raw recording','raw-start','outline',
      st.can_recover||connectionState(st)!=='connected'?'disabled':'');
 }
 const error=st.phase==='raw_interrupted'?'<p class="notice-inline">'+esc(st.last_error)+'</p>':'';
 return '<strong>'+esc(text)+'</strong><p class="small">'+esc(detail)+'</p>'+error+flowLive(r)+
   '<div class="controls">'+controls+'</div>';
}
function refreshRawPanel(){
 const panel=$('#raw-panel');
 if(!panel||guideActions)return;
 const cfg=$('#mag-readback');if(cfg)cfg.textContent=magnetometerSummary();
 const test=$('#sensor-check');if(test)test.disabled=!!S.status?.busy;
 updateReleaseSummary(S.status?.raw);
 const html=rawPanel();
 if(panel.dataset.rendered!==html){
   // Preserve the Stop button and keyboard focus while the saved counter advances.
   if(panel.querySelector('[data-act="raw-stop"]')&&html.includes('data-act="raw-stop"')){
     const temp=document.createElement('div');temp.innerHTML=html;
     for(const sel of ['strong','p.small'])panel.querySelector(sel).textContent=temp.querySelector(sel).textContent;
     const prompt=$('#flow-prompt'),next=$('#flow-prompt',temp);
     if(prompt&&next&&prompt.innerHTML!==next.innerHTML)prompt.innerHTML=next.innerHTML;
     const cue=$('[data-act="flow-cue"]',panel);
     if(cue)cue.disabled=!S.status.raw.cue_ready||performance.now()-observedAt>=1200;
   }else panel.innerHTML=html;
   panel.dataset.rendered=html;
 }
}
function rulerLabel(a){
 const r=a.ruler,h=r.hardware;
 return [a.name,a.id.slice(4,12),h.mount,h.magnet,h.orientation,h.chip,h.range,h.odr+' Hz',r.session.date,r.session.name,
   r.revision.slice(0,10),r.applicable_mm.join(' to ')+' mm','uncertainty screen '+num(r.uncertainty_mm,3)+' mm'].join(' · ');
}
function sampleRulerOptions(){
 const a=S.apparatus.find(x=>x.id===$('#sample-apparatus')?.value),field=$('#sample-ruler');
 $('#ruler-choice').hidden=$('#sample-method').value!=='displacement';
 field.replaceChildren(new Option(a?.ruler?'Select matching ruler':'No signed ruler approved. Use Direct magnetic.',''));
 if(a?.ruler)field.add(new Option(rulerLabel(a),a.ruler.revision));
}
async function updateRulerPreview(fresh){
 const field=$('#live-ruler'),z=$('[data-read="z"]'),message=$('#live-ruler-note');
 if(!field)return;
 const id=field.value,rig=S.apparatus.find(x=>x.id===id),now=performance.now();
 function clear(note){
  z.textContent='—';message.textContent=note;field.points=[];
  const c=$('#position-plot');c.getContext('2d').clearRect(0,0,c.width,c.height);
 }
 if(!fresh||!id){clear(id?'Awaiting a fresh reading.':'Raw magnetic counts only.');return}
 if(now-(field.updated||0)>2200)clear('Waiting for a checked field.');
 if(field.pending||now<field.next)return;
 field.pending=true;field.next=now+900;
 try{
  const p=await api('/calibration-hub/position','POST',{setup:id,revision:rig.ruler.revision,live:true});
  if(!field.isConnected||id!==field.value||!readings().ok||performance.now()-now>2000)return;
  field.updated=now;
  z.textContent=num(p.z_mm,2);
  message.textContent='Checked '+p.applicable_mm.join(' to ')+' mm · uncertainty screen '+num(p.uncertainty_mm,3)+' mm. '+p.warning;
  field.points=[...(field.points||[]).slice(-119),[Date.now()/1000,p.z_mm]];
  drawPlot('position-plot',field.points,['Signed displacement (mm)'],['#087f81']);
 }catch(err){if(field.isConnected&&id===field.value)clear(err.message)}
 finally{field.pending=false}
}
function sensorPage(){let d=S.status?.device||{},profiles=S.profiles,profile=profiles.find(p=>p.id===S.selectedProfile)||profiles.find(p=>p.active)||profiles[0];if(profile)S.selectedProfile=profile.id;
 return pageTitle('LIVE INSTRUMENT / MAGNETOMETER','Sensors & distance','Monitor magnetic XYZ directly, inspect temperature and noise, and verify position against a real ruler. Historical distance models remain separate by geometry.')+
 block('Continuous raw recording','RAW1 · No scientific qualification. Keep the board powered. If transfer stalls, the board stops before overwriting unsaved data.',
   '<p id="mag-readback" class="small">'+esc(magnetometerSummary())+'</p>'+streamPreview()+'<div id="raw-panel">'+rawPanel()+'</div>'+
   '<p class="small">Hold steady, then mark equilibrium or a signed hold. Each saves up to 100 preceding committed rows. Review references to adjust the interval. Marks use the PC clock and last saved tick.</p><div class="controls">'+
   button('Check sensor and recording','run-self-test','outline','id="sensor-check"'+(S.status?.busy?' disabled':''))+
   button('Saved and interrupted recordings','raw-archives','outline')+'</div>')+
 `<div class="grid four">${valueCard('Bx raw',`<span data-read="bx">${num(d.xyz?.[0],0)}</span>`,'Signed magnetometer counts')}${valueCard('By raw',`<span data-read="by">${num(d.xyz?.[1],0)}</span>`,'Signed magnetometer counts')}${valueCard('Bz raw',`<span data-read="bz">${num(d.xyz?.[2],0)}</span>`,'Signed magnetometer counts')}${valueCard('Signed displacement',`<span data-read="z">${num(d.position?.z_mm,2)}</span> <span class="metric-unit">mm</span>`,'Requires a matching signed ruler')}</div>
 <div class="grid two" style="margin-top:17px">${block('Magnetic field over time','Browser-polled diagnostic XYZ, not the 100 Hz raw capture',`<div class="plot-box"><canvas class="plot" id="sensor-plot"></canvas><div class="legend"><span><i style="background:#d28a49"></i>Bx</span><span><i style="background:#08a991"></i>By</span><span><i style="background:#4889b3"></i>Bz</span></div></div>
 ${info('Raw magnetometer counts are not μT unless calibrated to physical units. The magnitude |B| is shown for strength diagnostics; each axis includes magnetic background. Do not convert magnitude directly to distance.')}`)}
 ${block('Position and environmental readings','Choose only the matching mount, orientation and magnetic background.',`<label for="live-ruler">Live ruler preview</label><select id="live-ruler" class="select"><option value="">Raw counts only</option>${S.apparatus.filter(a=>a.ruler).map(a=>`<option value="${esc(a.id)}">${esc(rulerLabel(a))}</option>`).join('')}</select>
 <p id="live-ruler-note" class="helptext">Raw magnetic counts only.</p><a href="/web/hub.html">Review ruler calibration</a>
 <div class="plot-box"><canvas id="position-plot" class="plot"></canvas><div class="plot-caption">Signed mm from equilibrium, positive down. Preview only. A rejected field resets this plot.</div></div>
 <div class="line-stats" style="margin-top:15px"><div class="mini-stat"><span>Temperature</span><strong><span data-read="temp">${num(d.temp,1)}</span> °C</strong></div><div class="mini-stat"><span>Browser poll rate</span><strong><span data-read="rate">—</span> Hz</strong></div><div class="mini-stat"><span>Peak axis field</span><strong><span data-read="field">—</span></strong></div></div>
 <p class="notice-inline">Physical fresh-sampling rate is measured from acquired sample timestamps, not from this live preview.</p>`)}
 </div><div class="grid two" style="margin-top:16px">${block('Ruler verification or new measured point','The easiest way to improve an existing calibration',`<div class="form-field"><label for="sensor-profile">Selected physical calibration profile</label><select id="sensor-profile">${profiles.map(p=>`<option value="${esc(p.id)}" ${p.id===S.selectedProfile?'selected':''}>${esc(p.name)} ${p.verified?'✓ verified':'· unverified'}</option>`).join('')}</select></div>
 ${callout('Legacy ruler comparison only','Historical checks use the original ruler origin. Use Calibration hub for a measured setup and signed displacement.','warn')}
 <div class="form-row">${field('Legacy ruler Z (mm)','ruler-distance','number','','Keep the original profile origin. For signed travel from equilibrium use Calibration hub.','step="any" min="0" max="300"')}<div class="form-field"><label for="ruler-purpose">What is this observation for?</label><select id="ruler-purpose"><option value="verification">Verify accuracy (does not train model)</option><option value="candidate">Add new measured calibration anchor</option></select><div class="helptext">Always keep independent tests separate from training.</div></div></div>
 <div class="controls">${button('Capture 10 observations','ruler-snapshot','primary',S.status?.connected?'':'disabled')}${button('Save measured point','ruler-save','outline',S.sensorSnap&&!S.status?.demo?'':'disabled')}${button('Find matching old calibrations','ruler-match','outline',S.sensorSnap?'':'disabled')}</div>
 <p class="helptext">${!S.status?.connected?'Connect a device before capturing.':S.status.demo?'Demo is only for practice. Use a physical sensor to save a measured point.':!S.sensorSnap?'Take a fresh snapshot before saving or comparing.':'Check the ruler reading before saving.'}</p>
 ${S.sensorSnap?`<div class="mini-stat" style="margin-top:15px"><span>Last captured field · n=${S.sensorSnap.n}</span><strong class="mono">${S.sensorSnap.xyz.map(v=>num(v,1)).join(' · ')}</strong><div class="small muted">SD: ${S.sensorSnap.sd.map(v=>num(v,2)).join(' / ')} counts</div></div>`:''}
 ${S.rulerLast?callout('Observation saved',S.rulerLast.role==='verification'?`Prediction: ${num(S.rulerLast.verification.predicted_mm,2)} mm · error: ${num(S.rulerLast.verification.error_mm,2)} mm`: 'New measured point saved as candidate. It has not changed or overwritten the active profile.') : ''}
 ${info('New points are immutable records. Build a candidate revision, then measure at least two separate ruler positions not used to fit it. Only activate after these tests. We never merge old v4, v6 and v7 sessions without evidence that their magnet, sensor gap and background are physically compatible.')}`)}
 ${block('Hardware diagnostics','Check each peripheral and the magnetic environment',`<ul class="quality-list"><li>ESP32: <strong data-link-state>${esc(statusText(S.status))}</strong></li>
 <li>QMC5883L (I²C 0x0D) · <strong data-sensor="magnetic">Checking</strong></li>
 <li>DS18B20 (GPIO4) · <strong data-sensor="thermometer">Checking</strong></li>
 <li>LCD1602 (I²C) · <strong data-sensor="lcd">Checking</strong></li>
 <li>Noise SD in counts · <strong data-sensor="noise">Checking</strong></li>
 <li>Strong-field advisory · <strong data-sensor="advisory">Checking</strong></li></ul>
 ${button('Open wiring and troubleshooting','go-advanced','outline')}
 ${info('A 100 nF capacitor near magnetometer power reduces supply transients, not field saturation. Secure the sensor rigidly, keep magnetic metals and motors away, verify common ground, and inspect all axes for overflow or abrupt field changes.')}`)}</div>
 ${block('Calibration science','What counts as a reliable measurement?',`<div class="grid two"><div class="mini-stat"><span>Original Z-Stable v6</span><strong>7 anchors</strong><span>90–165 mm · original geometry</span></div><div class="mini-stat"><span>Library sources</span><strong>${S.datasets.length} files</strong><span>Measured, index, historic, planned and simulated kept distinct</span></div></div>
 ${callout('All data are available, not blindly averaged','Using 158 historical measured vectors together is valuable for comparison, drift detection, and separate models. Averaging incompatible magnetic configurations would reduce accuracy, not improve it.')}
 ${button('Open Calibration Intelligence','go-library','outline')}`)}</div>`}
function libraryPage(){let profiles=S.profiles;let visible=S.datasets.filter(m=>(S.libraryCategory==='all'||m.category===S.libraryCategory)&&(!S.librarySearch||JSON.stringify(m).toLowerCase().includes(S.librarySearch.toLowerCase())));
 return pageTitle('INTELLIGENT CALIBRATION ARCHIVE','Calibration library','All original sources are indexed and protected. Compare geometry before combining physical measurements. Build independent revisions, and keep simulated values out of measured calibration.',button('Check live sensor','go-sensor','outline'))+
 `<div class="grid three">${valueCard('Archived files',S.datasets.length,'Preserved original CSV bytes',chip('SOURCE FILES','blue'))}${valueCard('Position profiles',profiles.length,'Measured versions, never overwritten')}${valueCard('Available measured sets',S.datasets.filter(m=>m.category==='measured').length,'Inspect original source/provenance before reuse')}</div>
 <div class="grid two" style="margin-top:18px">${block('Active and candidate profiles','A candidate cannot replace the old model without independent ruler checks',`<div class="rows">${profiles.map(p=>`<div class="history-entry"><div><strong>${esc(p.name)}</strong><p>${esc(p.geometry)} · ${p.anchors_count} anchors</p></div>${p.active?chip('ACTIVE','good'):chip('CANDIDATE','blue')}<button class="btn btn-outline btn-sm" data-act="profile-details" data-id="${p.id}">Inspect</button></div>`).join('')}</div>`)}
 ${block('Calibration intelligence','Helpful next measurements, not fabricated ruler readings',`${callout('Keep magnetic sessions separate','We compare all archives by actual XYZ fields and matching ruler coordinates. Data from different sensor gaps, magnets, or orientations cannot be pooled automatically.')}
 <p class="muted small">Use independent ruler positions between existing anchors to check the active profile. Keep new observations separate from training points.</p>
 <div class="controls">${button('Add live ruler point','go-sensor','outline')}${button('Compare two source sets','compare-sources','outline')}</div>`)}
 </div><section class="card" style="margin-top:18px"><div class="card-head"><div><h2>Every source dataset</h2><p>Source manifests and original CSV values remain intact. Planned points are not measured points.</p></div><div class="row wrap"><input id="library-search" class="input search" placeholder="Search by filename or session" value="${esc(S.librarySearch)}" aria-label="Search datasets"><select id="library-category" aria-label="Dataset category" class="select" style="width:175px"><option value="all">All categories</option><option value="measured">Measured sources</option><option value="index_or_duplicate">Indices / duplicates</option><option value="planned_or_modelled">Plans / models</option><option value="context_or_evidence">Context / evidence</option></select></div></div>
 <div class="table-wrap"><table class="table"><thead><tr><th>File / source</th><th>Evidence type</th><th>Rows</th><th>Action</th></tr></thead><tbody>${visible.length?visible.slice(0,200).map(m=>`<tr><td><strong>${esc(m.title)}</strong><br><span class="faint small">${esc(m.filename)}</span></td><td>${chip(m.category.replaceAll('_',' '),m.category==='measured'?'good':m.category==='planned_or_modelled'?'warn':'outline')}</td><td>${m.rows}</td><td><button class="btn btn-outline btn-sm" data-act="preview-dataset" data-id="${m.id}">Open</button></td></tr>`).join(''):'<tr><td colspan="4">No datasets match. Clear the search or change category.</td></tr>'}</tbody></table></div></section>`}
function simulationPage(){let v=S.simulationSettings,p=S.simulation;return pageTitle('SIMULATION STUDIO','Understand the dynamics','Explore the spring–sphere system with the scientific twin or the original teaching model.','<a class="btn primary" href="/web/twin.html">Open scientific digital twin</a>')+
 `<div class="grid two"><section class="card"><div class="card-head"><div><h3>Virtual spring &amp; sphere</h3><p>Numerical motion synchronized with physical graphs</p></div>${chip('SIMULATION ONLY','warn')}</div><canvas id="sim-motion" width="620" height="350" class="plot tall" style="background:linear-gradient(#f8fcfb,#e9f5f4);border:1px solid #e0efed;border-radius:9px"></canvas>
 <div class="row-between" style="margin-top:12px"><span class="mono small">t = <span id="sim-time">0.00</span> s</span><div class="row">${button(S.simulationRun?'Pause':'Play','sim-play','outline')}${button('Restart','sim-restart','outline')}</div></div>
 <div class="legend"><span><i style="background:#0b8a80"></i>Immersed body</span><span>Movement relative to physical equilibrium</span></div></section>
 <section class="card"><div class="card-head"><div><h3>Choose the fluid and motion</h3><p>All defaults are illustrative until actual apparatus dimensions are measured</p></div></div>
 <details class="details" ${guide.on()?'':'open'}><summary>Apparatus, sphere and density</summary><div class="form-row">${field('Spring k (N/m)','sim-k','number',v.k,'Current nominal: 7 N/m','min="0.5" max="30" step="any"')}${field('Moving mass (kg)','sim-mass','number',v.mass_kg,'Unmeasured example: 0.085 kg','step="any" min="0.02" max="0.8"')}</div>
 <div class="form-row" style="margin-top:12px">${field('Sphere radius (mm)','sim-radius','number',v.radius_mm,'Illustrative equivalent sphere','step="any" min="3" max="50"')}${field('Fluid density (kg/m³)','sim-rho','number',v.density,'Independent measured density','step="any" min="400" max="2000"')}</div>
 </details><div class="form-row" style="margin-top:12px">${field('Dynamic viscosity (cP)','sim-mu','number',v.mu_cp,'Simulation parameter, not an estimated result','step="any" min="0.1" max="30000"')}${field('Release (mm)','sim-amp','number',v.amplitude_mm,'Suggested experiment 30–40 mm','step="any" min="1" max="80"')}</div>
 ${button('Run physics simulation  →','sim-run','primary','style="margin-top:17px"')}
 <details class="details advanced-only" style="margin-top:14px"><summary>Advanced force-model parameters</summary><div class="details-body"><div class="form-row">${field('Dry viscous c₀ (N·s/m)','sim-c0','number',v.dry_c,'Independent mechanical loss, assumed','min="0" step="any"')}${field('Friction F꜀ (N)','sim-friction','number',v.friction_n,'Approximate Coulomb friction','min="0" step="any"')}</div><div class="form-row" style="margin-top:11px">${field('Drag multiplier','sim-drag','number',v.drag_multiplier,'Unresolved wall/probe geometry','min="0.1" max="20" step="any"')}${field('Added mass coefficient','sim-added','number',v.added_mass,'0.5 ideal isolated sphere','min="0" max="2" step="any"')}</div></div></details>
 ${callout('Physics is conditional','Simulation estimates may be nonunique. None of these parameters were calibrated merely by loading the V6 sweep.','warn')}</section></div>
 <div class="grid two" style="margin-top:18px">${block('Displacement versus time','Numerical x in millimeters relative to immersed equilibrium',`<div class="plot-box"><canvas id="sim-xplot" class="plot"></canvas></div>`)}
 ${block('Velocity versus time','Moving body velocity in m/s; this is not bulk fluid flow',`<div class="plot-box"><canvas id="sim-vplot" class="plot"></canvas></div>`)}
 ${block('Mechanical energy','Nonlinear spring and kinetic energy, not magnetic E5',`<div class="plot-box"><canvas id="sim-eplot" class="plot"></canvas></div>`)}
 ${block('Physical interpretation','What the model assumes and predicts',p?`<div class="line-stats"><div class="mini-stat"><span>Effective mass</span><strong>${unit(p.parameters.effective_mass_kg,'kg',4)}</strong></div><div class="mini-stat"><span>Equilibrium extension</span><strong>${unit(p.parameters.equilibrium_spring_extension_mm,'mm',2)}</strong></div><div class="mini-stat"><span>Nominal natural f</span><strong>${unit(p.parameters.estimated_undamped_frequency_hz,'Hz',3)}</strong></div></div><p class="notice-inline">${esc(p.regime_note)}</p>`:'<div class="empty">Run the solver for derived quantities.</div>')}
 </div><section class="card" style="margin-top:18px"><div class="card-head"><div><h2>Original CFD reference gallery</h2><p>Imported images from SolidWorks. These are not a full transient CFD field solver.</p></div></div><div class="grid three">${['surface.jpeg','section.jpeg','paths.jpeg'].map((f,i)=>`<div><img class="art-image" alt="Original CFD image ${i+1}" src="/assets/cfd/${f}"><p class="muted small" style="margin-top:8px">${['Surface pressure contours','Flow-plane pressure distribution','Flow trajectories'][i]}</p></div>`).join('')}</div>${info('The pressure images in your source project do not establish measured drag, transient forces, or exact viscosity. The model includes approximate steady sphere drag and a vessel multiplier; use real fluid standards to identify the actual instrument.')}</section>`}
function frequencyCheckReport(d,path){
 const pair=d.comparison,titles={overlap:'Timing ranges overlap',separated:'Timing ranges are separate',
  inconclusive:'Timing is inconclusive',withheld:'Plausibility check withheld'};
 const interval=band=>band?band.map(cp).join(' – '):'None';
 const source=(title,side,info)=>{
  const obs=side.observations.frequency,run=info?.run;
  return `<p class="small"><strong>${title}</strong> · ${obs.value==null?'Frequency withheld':cp(obs.value)+' Hz'} · ${esc(side.evidence.source_id)}
   ${run?`<br>Rows ${run.start}–${run.stop-1} (zero-based) · ${run.peaks.cycles} peak intervals · ${run.zero.cycles} crossing intervals`:''}
   ${(info?.excluded||[]).map(x=>`<br>Excluded rows ${x.start}–${x.stop-1} · ${esc(x.reason)}`).join('')}</p>`;
 };
 const row=(label,key)=>`<tr><th scope="row">${label}</th>
  <td>${interval(d.support.selected.run[key].sensitivity_hz)}</td>
  <td>${interval(d.support.historical.run[key].sensitivity_hz)}</td>
  <td>${interval(d.method_overlap_hz[key])}</td></tr>`;
 return `<section data-plausibility="${esc(d.status)}">
  ${callout(titles[d.status],d.reason,d.status==='overlap'?'':'warn')}
  ${d.limits.length?`<ul>${d.limits.map(reason=>`<li>${esc(reason)}</li>`).join('')}</ul>`:''}
  ${d.common_hz?`<p><strong>Shared by both methods · ${interval(d.common_hz)} Hz</strong></p>`:''}
  ${d.method_overlap_hz?`<div class="table-wrap"><table class="table compact">
   <thead><tr><th>Timing (Hz)</th><th>Selected</th><th>Historical</th><th>Shared</th></tr></thead>
   <tbody>${row('Peaks','peaks')}${row('Zero crossings','zero')}</tbody></table></div>`:''}
  ${source('Selected',pair.current,d.support.selected)}${source('Historical',pair.historical,d.support.historical)}
  <p class="small">${esc(d.basis)} ${esc(d.scope)}</p>
  <a class="btn btn-outline" download href="/api${esc(path)}&amp;download=${esc(d.check_id)}">Download frequency check JSON</a>
 </section>`;
}
function historicalAnomalyReport(d,path){
 const pair=d.timing.comparison,titles={review:'Sustained frequency shift · review',no_flag:'No sustained shift flagged',withheld:'Departure check withheld'};
 const band=values=>values.map(cp).join(' – ');
 const source=(label,side,info)=>{
  const hz=side.observations.frequency.value;
  return `<p class="small"><strong>${label}</strong> · ${hz==null?'Frequency withheld':cp(hz)+' Hz'} · ${esc(side.evidence.source_id)}
   ${info?`<br>${info.cycles.length} paired cycles · ${info.unsupported} unsupported · longest supported sequence ${info.longest_supported}`:''}</p>`;
 };
 const events=d.events.map(e=>`<li><strong>${e.cycles} consecutive cycles ${esc(e.direction)} than history</strong>
  <br>Rows ${e.start}–${e.stop-1} · ${cp(e.first_tick_us/1e6)}–${cp(e.last_tick_us/1e6)} s on the recording clock
  <br>Smallest gap to the historical range · ${cp(e.minimum_gap_hz)} Hz</li>`);
 const cycles=d.reference_hz?d.support.selected.cycles:[];
 return `<section data-anomaly="${esc(d.status)}">
  ${callout(titles[d.status],d.reason,d.status==='no_flag'?'':'warn')}
  ${d.limits.length?`<ul>${d.limits.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:''}
  ${d.reference_hz?`<p><strong>Historical timing range · ${band(d.reference_hz)} Hz</strong></p>`:''}
  ${events.length?`<ul>${events.join('')}</ul>`:''}
  ${source('Selected',pair.current,d.support.selected)}${source('Historical',pair.historical,d.support.historical)}
  ${cycles.length?`<details><summary>Selected cycles and timing ranges</summary>
   <div class="table-wrap"><table class="table compact"><thead><tr><th>Rows</th><th>Peaks (Hz)</th><th>Crossings (Hz)</th><th>Direction</th></tr></thead>
   <tbody>${cycles.map(c=>`<tr><th scope="row">${c.start}–${c.stop-1}</th><td>${band(c.peak_range_hz)}</td>
    <td>${band(c.crossing_range_hz)}</td><td>${esc(c.direction)}</td></tr>`).join('')}</tbody></table></div>
    <p class="small">Rows start at zero. Each row range covers the peak and crossing observations for one full cycle.</p>
  </details>`:''}
  <p class="small">${esc(d.rule)} ${esc(d.scope)}</p>
  <a class="btn btn-outline" download href="/api${esc(path)}&amp;download=${esc(d.anomaly_id)}">Download departure check JSON</a>
 </section>`;
}
function holdNoiseReport(d,path){
 const show=v=>v==null?'Withheld':cp(v);
 const sd=axis=>axis?.resolved===false?'Flat':show(axis?.sd_counts);
 const side=(title,p)=>{
  const w=p.window;
  const values=Object.entries(p.axes).map(([axis,x])=>`<li>${axis} · median ${cp(x.median_counts)} · median absolute deviation ${cp(x.mad_counts)} · RMS step ${cp(x.step_rms_counts)} · span ${cp(x.span_counts)}</li>`);
  return `<section><p class="small"><strong>${title}</strong> · ${esc(p.source_id)}<br>${esc(p.reason)}
   ${w?`<br>Hold rows ${w.start}–${w.stop-1} (zero-based) · ${p.rows_used} used · ${cp(w.span_s)} s · median step ${cp(w.median_step_us/1000)} ms`:''}
   ${w?.skipped_conversion_flags?`<br>${w.skipped_conversion_flags} stored samples flagged skipped sensor conversions.`:''}
   <br>Recording totals · ${p.reconstructed_rows} reconstructed · ${p.unavailable_rows} unavailable. Both excluded.</p>
   ${values.length?`<details><summary>${title} hold statistics in counts</summary><ul>${values.join('')}</ul>
    <p class="small">RMS step is the root mean square of successive changes. Span is the largest count minus the smallest.</p></details>`:''}</section>`;
 };
 return `<section data-noise="${esc(d.status)}">
  ${callout(d.status==='diagnostic'?'Observed hold scatter':'Noise differences withheld',d.basis,d.limits.length?'warn':'')}
  ${d.limits.length?`<ul>${d.limits.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:''}
  <div class="table-wrap"><table class="table compact"><thead><tr><th>SD (counts)</th><th>Selected</th><th>Historical</th><th>Difference</th></tr></thead>
   <tbody>${['X','Y','Z'].map(axis=>`<tr><th scope="row">${axis}</th><td>${sd(d.selected.axes[axis])}</td>
   <td>${sd(d.historical.axes[axis])}</td><td>${show(d.sd_difference_counts[axis])}</td></tr>`).join('')}</tbody></table></div>
  ${side('Selected',d.selected)}${side('Historical',d.historical)}
  <p class="small">${esc(d.scope)}</p>
  <a class="btn btn-outline" download href="/api${esc(path)}&amp;download=${esc(d.noise_id)}">Download noise JSON</a>
 </section>`;
}
function bindHistoryCheck(root,base,d,id,route,label,renderReport){
 const button=$('#'+id,root),out=$('#'+id+'-result',root);
 button.onclick=async()=>{
  const path=base+'/'+route+'?'+new URLSearchParams({trial:d.current.evidence.source_id,
   historical:d.historical.evidence.source_id,comparison_id:d.comparison_id});
  button.disabled=true;
  out.textContent='Rechecking the two recordings…';
  try{
   const result=await api(path);
   if(out.isConnected)out.innerHTML=renderReport(result,path);
  }catch(err){out.innerHTML=callout(label+' unavailable',err.message,'warn')}
  finally{button.disabled=false}
 };
}
function historicalPlanReport(d,path){
 const pair=d.comparison,c=d.coverage,r=d.ruler,conditions=pair.current.evidence.conditions;
 const names=['Selected','Historical'],range=values=>values.map(cp).join(' to ')+' mm';
 const sources=[pair.current,pair.historical].map(({evidence:e},i)=>{
  const campaign=c?.campaigns[i];
  return `<li><strong>${names[i]}</strong> · ${esc(e.source_id)}<br>
   Batch · ${esc(e.conditions.batch||'unknown')}${campaign?` · ${esc(campaign.fluid)} · ${esc(campaign.day)}
    <br>${esc(campaign.role)} · registration ${esc(campaign.registered_status)} · campaign target ${cp(campaign.target)} releases`:''}</li>`;
 }).join('');
 return `<section data-plan="${esc(d.status)}">
  ${callout(c?'Advisory calibration plan':'Shared plan withheld',d.scope,c?'':'warn')}
  <ul>${sources}</ul>
  ${c?`<p>${cp(c.distinct_campaigns)} campaigns · ${cp(c.distinct_fluids)} fluid identities · ${cp(c.distinct_batches)} batches · ${cp(c.distinct_days)} acquisition days</p>
   <p>Setup · ${esc(conditions.geometry)} · ${esc(d.method)} · recorded stretch ${cp(conditions.stretch_mm)} mm at ${cp(conditions.temperature_C)} °C</p>`:
   `<ul>${d.limits.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`}
  ${r?`<h4>Independent position checks</h4>
   <p>Shared planning range · ${range(r.planning_mm)} (${esc(r.coordinate)})</p>
   ${r.validation_candidates.length?`<p><strong>Suggested validation positions · ${r.validation_candidates.map(p=>cp(p.z_mm)+' mm').join(', ')}</strong></p>
    <p class="small">Midpoints of the widest gaps, at least ${cp(r.clearance_mm)} mm from existing positions. These checks still need to be measured.</p>`:''}
   <details><summary>How the signed range was chosen</summary>
    <p>Ruler · ${esc(r.revision)}<br>Training session · ${esc(r.proof.training_session)}<br>
    Training positions · ${r.training_mm.map(cp).join(', ')} mm<br>
    Independent checks · ${r.independent_checks.map(x=>cp(x.z)+' mm ('+esc(x.role)+')').join(', ')}</p>
    <p>Selected travel · ${range(r.selected_mm)}<br>Historical travel · ${range(r.historical_mm)}<br>
    Applicable range · ${range(r.proof.applicable_mm)}<br>
    Allow for ruler uncertainty by moving each end of the overlap inward by ${cp(r.proof.uncertainty_mm)} mm.</p>
   </details>`:''}
  <h4>What to check next</h4>
  <ol>${d.steps.map(x=>`<li>${esc(x)}</li>`).join('')}</ol>
  <p><a class="btn btn-outline" download href="/api${esc(path)}&amp;download=${esc(d.plan_id)}">Download calibration plan JSON</a>
   <a href="/web/hub.html" target="_blank" rel="noopener">Review setups in Calibration hub ↗</a></p>
 </section>`;
}
function historicalFitReport(d,path){
 const seed=d.initialization,fit=d.candidate,chosen=fit?.status==='selected';
 const heading={ordinary:'Selected release start',historical:'Historical start',withheld:'Fit unavailable'}[seed.mode];
 const source=d.historical?.evidence,conditions=d.conditions;
 return `<section data-start="${esc(seed.mode)}">
  ${callout(heading+(seed.value!=null?' · '+cp(seed.value)+' Hz':''),seed.reason,(!fit||d.requested_source&&seed.mode!=='historical')?'warn':'')}
  ${seed.source_id?`<p class="small">Start source · ${esc(seed.source_id)}<br>Ordinary start · ${cp(seed.ordinary_hz)} Hz</p>`:''}
  ${conditions?`<p class="small">Historical source · ${esc(source.source_id)} · ${esc(conditions.status)}<br>
   Frequency tolerance · ${cp(seed.max_relative_difference*100)}% of selected timing. ${esc(d.limits.join(' '))}</p>`:''}
  ${fit?`<p><strong>${chosen?'Diagnostic fit':'Fit rejected'}</strong> · ${esc(fit.reason)}</p>
   ${chosen?`<p>Fitted frequency · <strong>${cp(fit.frequency_hz)} Hz</strong><br>Magnetic amplitude decay · ${cp(fit.rate_per_s)} 1/s</p>`:''}
   <p class="small">${d.window.rows} selected observations · ${esc(d.window.source_id)} · ${esc(d.coordinate)} signal</p>`:''}
  <p class="small">${esc(d.scope)}</p>
  <a class="btn btn-outline" download href="/api${esc(path)}&amp;download=${esc(d.fit_id)}">Download fit JSON</a>
 </section>`;
}
function bindHistoricalFit(root,base,d){
 const use=$('#history-start',root),fit=$('#history-fit',root),out=$('#history-fit-result',root);
 use.onchange=()=>{out.textContent=''};
 fit.onclick=async()=>{
  const params=new URLSearchParams({trial:d.current.evidence.source_id});
  if(use.checked){
   params.set('historical',d.historical.evidence.source_id);
   params.set('comparison_id',d.comparison_id);
  }
  const path=base+'/history-fit?'+params;
  const disabled=use.disabled;
  fit.disabled=use.disabled=true;
  out.textContent='Checking the selected release and fitting its observed motion…';
  try{
   const result=await api(path);
   if(out.isConnected)out.innerHTML=historicalFitReport(result,path);
  }catch(err){out.innerHTML=callout('Fit unavailable',err.message,'warn')}
  finally{fit.disabled=false;use.disabled=disabled}
 };
}
function comparisonReport(d,path){
 const side=(title,s)=>{
  const e=s.evidence,x=s.experiment;
  return `<section><h4>${title} · ${esc(x?x.label:e.source_id)}</h4>
   <div class="small">${x?esc([s.created,x.kind,x.fluid,x.method,x.density+' kg/m³',e.accepted?'Accepted':'Review'].join(' · '))+'<br>':''}
   ${esc(e.source_id)} · ${esc(s.recording.status)} · ${esc(s.signal)} signal</div>
   ${historicalEvidence(e)}
   <details><summary>Observation support</summary>
    <p>${esc([s.recording.reason,...s.notes].join(' '))}</p>
    ${d.rows.map(r=>`<p><b>${esc(r.label)}</b> · ${esc(s.observations[r.key].reason)}</p>`).join('')}
    ${s.ruler_revision?`<p>Ruler · ${esc(s.ruler_revision)}</p>`:''}
   </details></section>`;
 };
 const c=d.conditions,field=k=>k.replace('temperature_C','temperature (°C)').replace('stretch_mm','stretch (mm)')
  .replace('range_gauss','range (G)').replace('odr_hz','sensor rate (Hz)').replaceAll('_',' ').replaceAll('.',' · ');
 const changed=Object.entries(c.changes).map(([k,v])=>`<li>${esc(field(k))} · ${esc(JSON.stringify(v.current))} vs ${esc(JSON.stringify(v.historical))}</li>`);
 const value=v=>v==null?'Withheld':cp(v);
 const frequency=d.rows.find(r=>r.key==='frequency'),eligible=frequency.difference!=null;
 return `<div style="overflow-wrap:anywhere" data-comparison="${esc(d.status)}">
  ${callout(d.status==='diagnostic'?'Supported differences only':'Differences withheld',d.convention+' '+d.scope,d.limits.length?'warn':'')}
  <p><strong>Recorded conditions · ${esc(c.status)}</strong></p>
  ${changed.length?`<ul>${changed.join('')}</ul>`:''}
  ${c.unknown_fields.length?`<p>Unknown · ${esc(c.unknown_fields.map(field).join(', '))}</p>`:''}
  ${d.limits.length?`<ul>${d.limits.map(x=>`<li>${esc(x)}</li>`).join('')}</ul>`:''}
  <div class="table-wrap"><table class="table compact"><thead><tr><th>Observation</th><th>Selected</th><th>Historical</th><th>Difference</th></tr></thead>
   <tbody>${d.rows.map(r=>`<tr><th scope="row">${esc(r.label)} (${esc(r.unit)})</th>
    <td>${value(d.current.observations[r.key].value)}</td><td>${value(d.historical.observations[r.key].value)}</td>
    <td>${value(r.difference)}${r.sensitivity_mm?`<br><small>Ruler sensitivity · ${r.sensitivity_mm.map(cp).join(' to ')} mm</small>`:''}</td></tr>`).join('')}</tbody>
  </table></div>
  <p class="small">Differences are descriptive. They do not establish a physical change or statistical significance. Open observation support for each decision.</p>
  ${side('Selected',d.current)}${side('Historical',d.historical)}
  <p><a class="btn btn-outline" download href="/api${esc(path)}&amp;download=${esc(d.comparison_id)}">Download comparison JSON</a></p>
  <h4>Magnetic frequency plausibility</h4>
  <p>Check whether peak and zero-crossing times on both recordings support a common frequency. No fit is required.</p>
  <p><button type="button" class="btn btn-outline" id="history-check">Check frequency against history</button></p>
  <div id="history-check-result" aria-live="polite"></div>
  <h4>Frequency anomalies</h4>
  <p>Look for three or more consecutive cycles above or below the historical timing range. Review any flagged rows in the original recording.</p>
  <p><button type="button" class="btn btn-outline" id="history-anomalies">Check for sustained shifts</button></p>
  <div id="history-anomalies-result" aria-live="polite"></div>
  <h4>Pre-release noise</h4>
  <p>Compare variation in the original X, Y and Z counts while the magnet was held. Release motion and reconstructed samples are excluded.</p>
  <p><button type="button" class="btn btn-outline" id="history-noise">Compare hold noise</button></p>
  <div id="history-noise-result" aria-live="polite"></div>
  <h4>Fit a damped sinusoid</h4>
  <p>Only the selected release supplies observations. Its own frequency is the default starting point.</p>
  <label><input type="checkbox" id="history-start" ${eligible?'':'disabled'}> Try the historical starting frequency${eligible?' · '+cp(d.historical.observations.frequency.value)+' Hz':''}</label>
  <p class="small">${eligible?'The fit checks compatibility and timing again. If either check fails, it uses the ordinary start.':'Historical timing is unavailable for this pair. You can still check the selected release on its own.'}</p>
  <p><button type="button" class="btn btn-primary" id="history-fit">Fit selected release</button></p>
  <div id="history-fit-result" aria-live="polite"></div>
  <h4>Plan calibration checks</h4>
  <p>Review what these two releases cover and which independent measurements are still needed.</p>
  <p><button type="button" class="btn btn-outline" id="history-plan">Plan calibration checks</button></p>
  <div id="history-plan-result" aria-live="polite"></div>
 </div>`;
}
async function historyComparison(eid){
 const base=id=>'/experiments/'+encodeURIComponent(id);
 const saved=S.experiments.filter(e=>e.trial_count).map(e=>`<option value="exp:${esc(e.id)}">${esc(e.label)} · ${esc(e.created)} · ${esc(e.id.slice(0,8))}</option>`);
 modal('Compare with history',`<div id="history-compare">
  <p>Choose one release and a historical recording. This read-only review keeps each source separate.</p>
  <label>Selected release <select id="compare-current" disabled></select></label>
  <label>Historical source <select id="compare-source" disabled>
   <optgroup label="Built-in recordings">${$('#replay-file').innerHTML}</optgroup>
   <optgroup label="Saved experiments">${saved.join('')}</optgroup>
  </select></label>
  <div hidden><label>Historical release <select id="compare-previous"></select></label></div>
  <p><button type="button" class="btn btn-primary" id="compare-run" disabled>Compare recordings</button></p>
  <div id="compare-result" aria-live="polite">Loading release list…</div></div>`);
 const root=$('#history-compare'),current=$('#compare-current',root),source=$('#compare-source',root),
  previous=$('#compare-previous',root),run=$('#compare-run',root),out=$('#compare-result',root);
 let request=0;
 function options(data,omit){
  return data.trials.map((t,i)=>t.id===omit?'':`<option value="${esc(t.id)}">${esc(data.label)} · trial ${i+1} · ${esc(t.source)} · ${t.accepted?'Accepted':'Review'} · ${esc(t.created)}</option>`).join('');
 }
 const historical=()=>source.value.startsWith('exp:')?previous.value:source.value;
 async function choose(){
  const token=++request,savedId=source.value.startsWith('exp:')?source.value.slice(4):null;
  out.textContent='';run.disabled=true;previous.innerHTML='';previous.closest('div').hidden=!savedId;
  try{
   if(savedId){
    out.textContent='Loading release list…';
    const data=await api(base(savedId)+'/history-trials');
    if(token!==request||!root.isConnected)return;
    previous.innerHTML=options(data,current.value);
   }
   run.disabled=!historical()||!current.value;
   out.textContent=run.disabled?'Choose another experiment or archive. There is no second release here.':'';
  }catch(err){if(token===request)out.innerHTML=callout('Release list unavailable',err.message,'warn')}
 }
 current.onchange=source.onchange=choose;
 previous.onchange=()=>{out.textContent=''};
 run.onclick=async()=>{
  const path=base(eid)+'/history-comparison?'+new URLSearchParams({trial:current.value,historical:historical()});
  run.disabled=current.disabled=previous.disabled=source.disabled=true;
  out.textContent='Checking both recordings…';
  try{
   const result=await api(path);
   if(!root.isConnected)return;
   out.innerHTML=comparisonReport(result,path);
   bindHistoryCheck(out,base(eid),result,'history-check','history-plausibility','Frequency check',frequencyCheckReport);
   bindHistoryCheck(out,base(eid),result,'history-anomalies','history-anomalies','Departure check',historicalAnomalyReport);
   bindHistoryCheck(out,base(eid),result,'history-noise','history-noise','Noise comparison',holdNoiseReport);
   bindHistoryCheck(out,base(eid),result,'history-plan','history-calibration-plan','Calibration plan',historicalPlanReport);
   bindHistoricalFit(out,base(eid),result);
  }
  catch(err){out.innerHTML=callout('Comparison unavailable',err.message,'warn')}
  finally{run.disabled=current.disabled=previous.disabled=source.disabled=false}
 };
 try{
  const data=await api(base(eid)+'/history-trials');
  if(!root.isConnected)return;
  current.innerHTML=options(data);
  const accepted=data.trials.find(t=>t.accepted);
  if(accepted)current.value=accepted.id;
  source.disabled=current.disabled=false;
  await choose();
 }catch(err){out.innerHTML=callout('Release list unavailable',err.message,'warn')}
}
async function historyPage(){let list=S.experiments,focus=S.experimentFocus?await api('/experiments/'+S.experimentFocus).catch(()=>null):null;
 let out=pageTitle('EXPERIMENT HISTORY / COMPLETE PROVENANCE','Every trial, preserved','Guided continuous recordings are separate from accepted trial counts. Open the recordings to review magnetic motion and download evidence.',button('Saved and interrupted recordings','raw-archives','outline'))+
 `<section class="card" style="margin-bottom:16px"><h3>Replay an archived waveform</h3>
 <div class="controls"><select id="replay-file" aria-label="Archived recording">
 <option value="water_batch1_last">Water · batch 1</option><option value="water_batch2_last">Water · batch 2</option>
 <option value="water_batch1_fault">Water · batch 1 fault</option>
 <option value="mathlab-11001">Synthetic · MathLab case 11001</option></select>${button('Replay recording','replay-water','outline')}${button('Explore synthetic case 11001','analyse-example','outline')}</div></section>`+

 `<div class="grid two"><div class="card"><div class="card-head"><div><h3>Saved experimental sessions</h3><p>${list.length} in this installation · previous source archives retained separately</p></div></div><div class="rows">${list.length?list.map(e=>`<div class="history-entry"><div><strong>${esc(e.label)}</strong><p>${esc(e.kind)} · ${num(e.density,1)} kg/m³ · ${e.trial_count} captures · ${e.accepted_count} accepted</p></div><div class="controls"><button class="btn btn-outline btn-sm" data-act="view-experiment" data-id="${e.id}">Open</button><button class="btn btn-outline btn-sm" data-act="resume-experiment" data-id="${e.id}">Continue</button></div></div>`).join(''):'<div class="empty"><strong>No experiments yet</strong> Start with a guided known-fluid reference or Demo to learn the workflow.</div>'}</div></div>`;
 if(focus){out+=`<div class="card"><div class="card-head"><div><h3>${esc(focus.experiment.label)}</h3><p>${focus.attempts} captured attempts · ${focus.accepted} qualified physical trials</p></div>${chip(focus.complete?'TARGET MET':focus.practice_completed>=focus.target?'PRACTICE COMPLETE':'IN PROGRESS',focus.complete?'good':'warn')}</div>
 <div class="controls">${button('Export complete experiment','export-focused','primary')}${focus.trials.length?button('Compare with history','compare-history','outline',`data-id="${esc(focus.experiment.id)}"`):''}${button('Close details','close-history','outline')}</div>
 <div class="table-wrap" style="margin-top:14px"><table class="table"><thead><tr><th>Capture</th><th>Source</th><th>Quality</th><th>Magnetic D</th><th>Raw data</th></tr></thead><tbody>${focus.trials.map((x,i)=>`<tr><td><button class="btn btn-ghost btn-sm" data-act="view-trial" data-id="${x.id}">Trial ${i+1}</button></td><td>${esc(x.source)}</td><td>${chip(x.accepted?'Accepted':'Review',x.accepted?'good':'warn')}</td><td>${unit(x.features.magnetic_decay_index_per_s,'s⁻¹',3)}</td><td><a href="/api/trials/${x.id}/raw" target="_blank">CSV</a></td></tr>`).join('')}</tbody></table></div></div>`}
 out+='</div>';
 if(focus)out+=motionSummary(focus)+reportPanel(focus);
 if(S.trialFocus){let t=S.trialFocus;out+=`<section class="card" style="margin-top:18px"><div class="row-between"><h3>Trial details · ${esc(t.source)}</h3><div class="controls">${button('Replay traces','replay-trial','outline',`data-id="${t.id}"`)}${button('Close trial','close-trial','outline')}</div></div><div class="plot-box" style="margin-top:13px"><canvas id="history-wave" class="plot"></canvas></div>
 <div class="line-stats" style="margin-top:14px"><div class="mini-stat"><span>Frequency</span><strong>${unit(t.features.frequency_hz,'Hz',3)}</strong></div><div class="mini-stat"><span>Observed D</span><strong>${unit(t.features.magnetic_decay_index_per_s,'s⁻¹',4)}</strong></div><div class="mini-stat"><span>E5</span><strong>${unit(t.features.E5_signal_s,'s',4)}</strong></div></div>
 ${callout('Quality explanation',t.reason||'No explicit decision')}
 <details class="details advanced-only"><summary>Full scientific diagnostics and source metadata</summary><div class="details-body"><pre class="feature-mono">${esc(JSON.stringify({features:t.features,analysis:{method:t.analysis.method,source:t.analysis.source},capture:t.capture_id},null,2))}</pre></div></details></section>`}
 return out;}
function advancedPage(){let ap=S.apparatus.find(x=>x.id==='prototype-1')||{k:7,mass_kg:null,radius_m:null,vessel_mm:null},device=S.status?.device||{},firm=S.status?.identity?.firmware;
 return pageTitle('SETTINGS & DIAGNOSTICS','Instrument settings','Guided keeps the five-release defaults. Switch to Advanced to choose the analysis method, pilot or extended runs, and inspect processing limits.')+
 block('Configure a run','Settings are saved with each sample or model revision.',`<div class="workspace-controls">
 <button class="btn btn-outline" data-page="test">Acquisition</button><a class="btn btn-outline" href="/web/hub.html">Apparatus, uncertainty & models</a>
 <button class="btn btn-outline" data-page="results">Filters & raw data</button><a class="btn btn-outline" href="/web/twin.html">Simulation settings</a>
 <button class="btn btn-outline" data-page="scientist">Local AI</button></div>
 <ul class="field-guide advanced-only">
 <li><strong>Acquisition · VS5-M1.1</strong>Fixed 100 Hz target. Choose 10, 15 or 20 s on POST firmware, 4–45 mm travel, 2 or 3 distinct holds with NEG, and 3, 5 or 7 trials in Test fluid. Legacy models use an 18,000-count advisory. Counts alone cannot establish sensor overflow. RAW1 can record without holds.</li>
 <li><strong>Processing · M2</strong>Compare models in Results. Select the raw chord, unfiltered weighted or smoothed view. The Savitzky–Golay window (9 points, order 3) and quality thresholds are versioned. Display choices leave the original analysis unchanged.</li>
 <li><strong>Validation · M3</strong>Measure setup uncertainty and review holdouts in Calibration hub before approving a revision. Changing evidence requires a new review.</li>
 <li><strong>Local AI · M5</strong>Use rules or opt into the pinned qwen3.5:0.8b model in an analysis. The local runner reserves a 2,048 MiB free-memory check and a 45 s timeout. Rules remain available offline.</li></ul>`)+
 `<div class="grid two">${block('Prototype settings','For the original prototype only. Use Calibration hub for a measured rig and uncertainty.',`<div class="form-row">${field('Spring stiffness k (N/m)','app-k','number',ap.k,'Nominal 7; ideally measure with hanging masses','step="any"')}${field('Moving total mass (kg)','app-mass','number',ap.mass_kg??'','Weigh ball, magnet, holder and effective spring contribution','step="any"')}</div><div class="form-row" style="margin-top:11px">${field('Equivalent ball radius (m)','app-radius','number',ap.radius_m??'','Use caliper measurement, not the 15 mm simulation assumption','step="any"')}${field('Vessel inside width (mm)','app-vessel','number',ap.vessel_mm??'','Needed to evaluate wall confinement','step="any"')}</div>
 ${field('Geometry / assembly identifier','app-geometry','text',ap.geometry||'current_unverified','Change when magnet or sensor arrangement changes')}
 ${button('Save measured apparatus configuration','save-apparatus','primary','style="margin-top:15px"')}
 ${info('The oscillator equation is m_eff·x″ + k·x + fluid drag + mechanical loss = 0 around the immersed equilibrium. Buoyancy shifts equilibrium. A measured k and moving mass constrain virtual inverse ambiguity more effectively than adding synthetic calibration points.')}`)}
 ${block('ESP32 wiring & connection','Confirmed user pin assignments',`<div class="table-wrap"><table class="table compact"><tbody><tr><td>Magnetometer QMC SDA</td><td class="mono">GPIO21</td></tr><tr><td>Magnetometer QMC SCL</td><td class="mono">GPIO22</td></tr><tr><td>DS18B20 data</td><td class="mono">GPIO4</td></tr><tr><td>Sensor supply</td><td class="mono">3V3 / GND</td></tr><tr><td>LCD1602 SDA/SCL</td><td class="mono">GPIO21 / 22</td></tr><tr><td>Serial</td><td class="mono">115200 baud · VS5</td></tr></tbody></table></div>
 ${callout('5V danger','The ESP32 is not 5V tolerant. An LCD backpack powered from 5V may pull SDA/SCL high to 5V. Verify levels and use a suitable bidirectional I²C level shifter.','warn')}
 <div class="controls">${button('Connection diagnostics','open-connect','outline')}${button('Show LCD preview','lcd-preview','outline')}</div>
 <p class="notice-inline">Active firmware ${esc(firm||'not identified')}. VS5 and VS5.1 compatible, extra LCD guidance only in the optional VS7 source.</p>`)}
 ${block('Scientific glossary','Click any concept to read the precise meaning',`<details class="details"><summary>β, ζ, D and E5</summary><div class="details-body"><p><b>β (s⁻¹)</b> describes an exponential mechanical decay under an appropriate model. <b>ζ</b> is β divided by the undamped natural angular frequency for a linear oscillator. <b>Magnetic D (s⁻¹)</b> is a descriptive proxy; nonlinear sensing can separate it from mechanical β. <b>E5 (seconds)</b> is the integral of normalized squared magnetic signal, not physical energy.</p></div></details>
 <details class="details"><summary>Dynamic and kinematic viscosity</summary><div class="details-body">Dynamic viscosity μ characterizes resistance to shear (cP). Kinematic ν = μ/ρ (cSt). When μ is cP and ρ is kg/m³: ν(cSt) = 1000 × μ(cP)/ρ. Fluid temperature and density must be measured.</div></details>
 <details class="details"><summary>Why can't we simply use all 158 anchors in one curve?</summary><div class="details-body">Different historical datasets were acquired with different magnetic gaps, magnets, orientations or background fields. Their magnetic values for the same position need not match. All are indexed and can inform compatibility diagnosis and separate profiles, but mixing incompatible data creates a physically false curve.</div></details>
 <details class="details"><summary>Why is virtual viscosity often ambiguous?</summary><div class="details-body">At high Reynolds number, inertial drag, uncertain geometry, mechanical friction and magnetic nonlinearity can mimic viscosity changes. The uploaded V6 blind simulated holdouts found broad compatible ranges even when the simulated truth lay inside. A point candidate is not a validated physical viscosity.</div></details>
 <details class="details"><summary>How do reference fluids improve intelligence?</summary><div class="details-body">Known independently measured fluids provide experimental constraints. The app learns only from accepted physical trials and validates by holding out entire fluid conditions, avoiding data leakage from repeats of the same liquid. AI does not invent missing measurements.</div></details>`)}
 ${block('Data protection and deployment','Offline, locally recoverable and easy to share',`<ul class="quality-list"><li>Your SQLite database lives in your Windows LOCALAPPDATA folder, outside the application installation.</li><li>Every raw recording has its own CSV, metadata and analysis, saved as immutable files.</li><li>Original applications and research are preserved separately from this workspace.</li><li>The Windows launcher keeps the application separate from saved experiments.</li><li>Physical hardware verification is still required for actual viscosity accuracy.</li></ul><div class="controls">${button('Back up ALL data and raw captures (ZIP)','backup-full','outline')}${button('Back up database only','backup-db','outline')}${button('View system verification','show-verification','outline')}</div>
 ${info('Use the root Windows launcher. See START HERE.md for restore instructions and current release limitations.')}`)}</div>
 <section class="card" style="margin-top:18px"><div class="card-head"><div><h3>What is preserved?</h3><p>Nothing from the source history was deliberately destroyed.</p></div></div><div class="grid three"><div class="mini-stat"><span>Current app</span><strong>Studio 7</strong></div><div class="mini-stat"><span>Prior working versions</span><strong>Archived</strong></div><div class="mini-stat"><span>Virtual research</span><strong>V5 / V6</strong></div></div><p class="notice-inline">Old apps may be run separately for advanced legacy features, but must not open the same ESP32 COM port simultaneously.</p></section>`}
let previousFocus;
function modal(title,content,footer=''){previousFocus=document.activeElement;let root=$('#modal-root');root.innerHTML=`<div class="modal-backdrop"><section class="modal" role="dialog" aria-modal="true" aria-label="${esc(title)}"><header><div><div class="eyebrow">VIBRASENSE STUDIO</div><h2>${title}</h2></div><button class="x" data-act="close-modal" aria-label="Close">×</button></header>${content}<footer>${footer||button('Close','close-modal','outline')}</footer></section></div>`;root.querySelector('.x').focus()}
function modalClose(){if(!$('.modal'))return;stopComparison();$('#modal-root').innerHTML='';previousFocus?.focus()}
async function connectModal(){S.ports=await api('/ports').catch(()=>[]);let p=S.ports;
 modal('Connect to ESP32',`${callout('One connection for the entire application','Choose your real ESP32 serial port; every page shares this same connection. A Windows COM port cannot be forcibly stolen from Arduino Serial Monitor. If busy, close the Monitor, keep the sketch editor open, then retry.')}
 <div class="form-field"><label for="connect-port">Available serial ports</label><select id="connect-port">${p.length?p.map(r=>`<option value="${esc(r.port)}">${esc(r.port)} · ${esc(r.description)}</option>`).join(''):'<option value="">No COM ports detected</option>'}<option value="DEMO">DEMO · simulated device (not physical)</option></select></div>
 <div class="line-stats" style="margin-top:14px"><div class="mini-stat"><span>Baud</span><strong>115200</strong></div><div class="mini-stat"><span>Firmware</span><strong>VS5.0 / VS5.1</strong></div><div class="mini-stat"><span>Current link</span><strong data-link-state>${esc(statusText(S.status))}</strong></div></div>
 ${S.status?.busy?callout('Recording in progress','Finish or stop the capture before switching devices.','warn'):''}${callout('Check firmware compatibility','Supported firmware is VS5.0 or VS5.1 with QMC5883L at 100 Hz. Opening USB may reset the board. Protect any unsaved recording before changing ports.','warn')}`,
 button('Connect selected device','do-connect','primary',S.status?.busy?'disabled':'')+button('Try Demo instead','demo-connect','outline',S.status?.busy?'disabled':'')+button('Disconnect','do-disconnect','ghost',!S.status?.connected||S.status?.busy?'disabled':''))}
function pickFormValues(){return {kind:S.kind,name:$('#sample-name')?.value.trim(),fluid:$('#sample-name')?.value.trim(),density:$('#sample-density')?.value,
 ruler_revision:$('#sample-ruler')?.value||null,
 temperature:$('#sample-temp')?.value||null,density_uncertainty:$('#density-uncertainty')?.value,enhanced:$('#reference-mode')?.value==='enhanced',post_seconds:+$('#post-seconds')?.value,release_mm:+$('#sample-stretch')?.value,method:$('#sample-method')?.value||'direct',target_trials:$('#sample-trials')?.value||5,
 reference_cp:$('#reference-cp')?.value||null,reference_source:$('#reference-source')?.value.trim()||'',notes:$('#sample-notes')?.value||'',apparatus:$('#sample-apparatus')?.value||'prototype-1'} }
async function simulateRequest(settings=S.simulationSettings){
 if(S.simulating)return false;
 S.simulating=true;
 try{
  const r=await api('/simulate','POST',settings);
  S.simulationSettings=settings;S.simulation=r;S.simulationFrame=0;S.simulationRun=false;
  if(S.page==='simulation'){const b=$('[data-act="sim-play"]');if(b)b.textContent='Play';drawSimulation()}
  return true;
 }catch(err){toast(err.message+'. Check the inputs and run again.','error');return false}
 finally{S.simulating=false}
}
let lastAnimation=0,frameReq=0;
function drawMechanical(){let canvas=$('#sim-motion');if(!canvas||!S.simulation)return;const c=canvas.getContext('2d');let rect=canvas.getBoundingClientRect(),w=Math.max(360,rect.width||600),h=Math.max(250,rect.height||350),dpr=Math.min(2,window.devicePixelRatio||1);canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);c.scale(dpr,dpr);
 const row=S.simulation.series[Math.min(S.simulationFrame,S.simulation.series.length-1)];const t=row[0],mm=row[1];c.clearRect(0,0,w,h);
 let cx=w*.47,restY=h*.62,cy=restY-mm*2.5;cy=Math.max(86,Math.min(h-40,cy));let vesselW=Math.min(220,w*.44);c.fillStyle='#e4f4f1';c.fillRect(cx-vesselW/2,105,vesselW,h-120);c.strokeStyle='#8cc7c2';c.lineWidth=2;c.strokeRect(cx-vesselW/2,105,vesselW,h-120);
 c.strokeStyle='#2c5261';c.lineWidth=8;c.lineCap='round';c.beginPath();c.moveTo(cx-35,22);c.lineTo(cx+35,22);c.stroke();c.lineWidth=2.4;c.strokeStyle='#ae7c4d';c.beginPath();c.moveTo(cx,24);for(let i=0;i<=13;i++){let Y=32+(cy-56-32)*i/13;let X=cx+(i===0||i===13?0:i%2===0?-17:17);c.lineTo(X,Y)}c.stroke();
 c.beginPath();c.moveTo(cx,cy-24);c.lineTo(cx,cy-20);c.strokeStyle='#436873';c.stroke();
 c.fillStyle='#526f7d';c.beginPath();c.arc(cx,cy,24,0,2*Math.PI);c.fill();c.strokeStyle='#203a45';c.lineWidth=3;c.stroke();c.fillStyle='#a6c2c8';c.beginPath();c.arc(cx-7,cy-6,7,0,2*Math.PI);c.fill();c.fillStyle='#0e978f';c.fillRect(cx+19,cy-12,12,24);
 c.strokeStyle='#75969c';c.setLineDash([5,5]);c.beginPath();c.moveTo(cx-128,restY);c.lineTo(cx-38,restY);c.stroke();c.setLineDash([]);
 c.fillStyle='#2b7384';c.fillRect(cx+vesselW/2+20,h*.57,38,34);c.fillStyle='#fff';c.font='11px Segoe UI';c.fillText('QMC',cx+vesselW/2+23,h*.57+20);
 c.fillStyle='#587b83';c.font='12px Segoe UI';c.fillText('Equilibrium',cx-143,restY-8);c.fillText('Current x = '+num(mm,2)+' mm',14,h-14);c.fillText('t = '+num(t,2)+' s',w-90,h-14);
 let txt=$('#sim-time');if(txt)txt.textContent=num(t,2);
}
function drawSimulation(){if(!S.simulation)return;let rows=S.simulation.series;
 drawPlot('sim-xplot',rows.map(r=>[r[0],r[1]]),['Position'],['#087e81']);drawPlot('sim-vplot',rows.map(r=>[r[0],r[2]]),['Velocity'],['#d28a49']);drawPlot('sim-eplot',rows.map(r=>[r[0],r[4]]),['Energy'],['#4a82b3']);drawMechanical();}
function animationLoop(ts){if(S.page!=='simulation'||!S.simulationRun||!S.simulation)return;let d=(ts-lastAnimation)/1000;lastAnimation=ts;
 if(d<1){let n=S.simulation.series.length;let t=S.simulation.series[Math.min(S.simulationFrame,n-1)][0]+Math.max(0,d);
  let step=S.simulation.series[1][0]-S.simulation.series[0][0];S.simulationFrame=Math.min(n-1,Math.ceil(t/step));if(S.simulationFrame===n-1){S.simulationRun=false;let b=$('[data-act="sim-play"]');if(b)b.textContent='Replay'}}
 drawMechanical();if(S.simulationRun)frameReq=requestAnimationFrame(animationLoop)}
function startAnimation(){cancelAnimationFrame(frameReq);lastAnimation=performance.now();frameReq=requestAnimationFrame(animationLoop)}
async function datasetPreview(did){let r=await api('/calibration/datasets/'+did);S.datasetPreview=r;let m=r.catalog;let measured=m.category==='measured';
 modal(esc(m.title),`<p class="muted small">${esc(m.filename)} · ${m.rows} rows · ${esc(m.kind)}</p>
 ${historicalEvidence(r.evidence)}
 <p class="small muted" style="margin:10px 0">Provenance: ${esc((m.origins||[]).slice(0,2).join(' • '))}</p>
 <div class="table-wrap" style="max-height:285px;overflow:auto"><table class="table compact"><thead><tr>${r.columns.slice(0,7).map(c=>`<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${r.rows.slice(0,18).map(row=>`<tr>${r.columns.slice(0,7).map(c=>`<td>${esc(row[c])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
 ${measured?`<div class="form-field" style="margin-top:14px"><label for="dataset-geometry">Current apparatus geometry identifier (must match this dataset)</label><input id="dataset-geometry" value="${esc('historic_'+m.filename.split('.')[0])}"><span class="helptext">Imported profiles stay inactive until validated against the current physical assembly.</span></div>`:callout('Not direct physical training data','Plans, duplicates and modeled points can guide diagnosis but cannot become new experimental ruler observations.','warn')}`,
 `<a class="btn btn-outline" href="/api/calibration/datasets/${did}/csv" target="_blank">Download original CSV</a>`+(measured?button('Import as separate candidate','import-dataset','primary',`data-id="${did}"`):'') )}
async function profileDetails(id){let r=await api('/calibration/profile/'+id);let p=r.profile,obs=r.observations;
 modal(esc(p.name),`<p class="muted small">Geometry: ${esc(p.geometry)} · ${p.anchors.length} existing knots</p>${callout(p.verified?'Profile independently checked':'Candidate / historical profile',p.notes,p.verified?'':'warn')}
 <div class="table-wrap" style="max-height:240px;overflow:auto"><table class="table compact"><thead><tr><th>Ruler Z</th><th>Bx</th><th>By</th><th>Bz</th><th>Source</th></tr></thead><tbody>${p.anchors.map(a=>`<tr><td>${num(a.z,1)} mm</td><td>${num(a.bx,1)}</td><td>${num(a.by,1)}</td><td>${num(a.bz,1)}</td><td class="small">${esc(a.source)}</td></tr>`).join('')}</tbody></table></div>
 <p class="small muted" style="margin-top:14px">Captured new points: ${obs.filter(o=>o.role==='candidate').length} candidates; ${obs.filter(o=>o.role==='verification').length} independent checks</p>
 ${obs.filter(o=>o.role==='candidate').length?`<div class="form-field" style="margin-top:13px"><label>New measured points to include in a new revision</label>${obs.filter(o=>o.role==='candidate').map(o=>`<label class="row"><input type="checkbox" class="candidate-check" value="${o.id}" checked> ${num(o.z_mm,1)} mm · ${esc(o.source)}</label>`).join('')}</div>`:''}
 <div class="form-field" style="margin-top:13px"><label><input type="checkbox" id="profile-ack"> I confirm this exact magnet, ball, sensor gap and orientation match the profile.</label></div>`,
 button('Create candidate revision','create-revision','outline',`data-id="${id}"`)+button('Activate after independent checks','activate-profile','primary',`data-id="${id}"`) )}
async function compareSources(){let all=S.datasets.filter(x=>x.category==='measured');modal('Compare physical calibration sessions',`${callout('Do not merge on appearance alone','The comparison uses matching ruler Z coordinates and the XYZ vector differences. It never changes the active profile.')}
 <div class="form-row"><div class="form-field"><label for="compare-one">First measured dataset</label><select id="compare-one">${all.map(d=>`<option value="${d.id}">${esc(d.title)}</option>`).join('')}</select></div>
 <div class="form-field"><label for="compare-two">Second measured dataset</label><select id="compare-two">${all.map((d,i)=>`<option value="${d.id}" ${i===1?'selected':''}>${esc(d.title)}</option>`).join('')}</select></div></div><div id="compare-result" class="rows" style="margin-top:15px"></div>`,button('Evaluate shared coordinates','evaluate-comparison','primary'))}
function lcdPreview(){let pages=[['VibraSense Ready','Choose your mode'],['Calibration Mode','Check reference'],['Unknown Fluid','Check sensors'],['Equilibrium','Hold target still'],['Hold at +A','Hold and save'],['Wait','Keep holding'],['Release now','Gently, once'],['Capturing','Keep clear'],['Downloading','Keep connected'],['Analyzing','Please wait'],['Trial accepted','Review on PC'],['RETEST','Check PC']];
 modal('LCD1602 guided display',`<p class="muted small">16×2 hardware display pages for optional VS5.1 firmware. Previous VS5 firmware has limited screens. Real UI updates require compatible firmware and a safe I²C bus.</p>
 <div class="lcd-shell"><div class="lcd-display" id="lcd-preview"><div>${pages[0][0].padEnd(16)}</div><div>${pages[0][1].padEnd(16)}</div></div></div><div class="controls"><button class="btn btn-outline" data-act="lcd-prev">← Previous</button><button class="btn btn-primary" data-act="lcd-next">Next →</button><span class="muted small" id="lcd-counter">1 / ${pages.length}</span></div>
 <p class="muted small" style="margin-top:12px">These pages are illustrative. The last screen is an example, not a real result.</p>`);
 S.lcdPages=pages;S.lcdIndex=0;}
function lcdStep(shift){S.lcdIndex=Math.max(0,Math.min(S.lcdPages.length-1,S.lcdIndex+shift));let x=S.lcdPages[S.lcdIndex];$('#lcd-preview').innerHTML=`<div>${esc(x[0].padEnd(16))}</div><div>${esc(x[1].padEnd(16))}</div>`;$('#lcd-counter').textContent=`${S.lcdIndex+1} / ${S.lcdPages.length}`}
async function instrumentSelfTest(){
 const data=await api('/self-test');
 const rows=data.checks.map(c=>`<tr><td><strong>${esc(c.title)}</strong></td><td>${chip(c.status.toUpperCase(),c.status==='pass'?'good':c.status==='fail'?'bad':'warn')}</td><td><span>${esc(c.detail)}</span>${c.status!=='pass'&&c.action?`<p class="muted small" style="margin-top:6px">Next: ${esc(c.action)}</p>`:''}</td></tr>`).join('');
 modal('Read-only instrument self-test',`${callout('Accuracy requires physical comparison','The ESP32 reports sensor presence and values, but the app cannot confirm temperature/distance accuracy or I2C electrical safety without bench checks.','warn')}
 <p class="muted small">XYZ · ${esc(data.telemetry.xyz?.join(' / ')||'—')} counts &nbsp; Temperature · ${unit(data.telemetry.temp,'°C')} &nbsp; LCD · ${data.telemetry.lcd_ok?'reported present':'unavailable'}</p>
 <p class="muted small">Mode · ${esc(data.mode)}. Live XYZ ready · <strong>${data.ready_for_raw_capture?'YES':'NOT YET'}</strong>. Viscosity review · <strong>${data.ready_for_viscosity_review?'POSSIBLE AFTER EXPERIMENT':'NOT YET'}</strong>.</p>
 <p class="muted small">A raw recording can preserve failed attempts. Saved recording checks describe that run only.</p>
 <div class="table-wrap"><table class="table"><thead><tr><th>Subsystem</th><th>Status</th><th>What this means / next action</th></tr></thead><tbody>${rows}</tbody></table></div>
 <p class="muted small">${esc(data.notice)}</p>`);
}
async function verificationModal(){const data=await api('/verification');modal('Scientific acceptance matrix',`<p class="muted small">This release has software-level tests. Results below are NOT claims about your untested physical ESP32.</p>
 ${callout('Physical acceptance remains open',data.required.join(' · '),'warn')}
 <div class="table-wrap"><table class="table"><thead><tr><th>Subsystem</th><th>Software status</th><th>Physical validation</th></tr></thead><tbody>${[['VS5 protocol','Available + tests','Not tested here'],['QMC raw acquisition','Code implemented','Needs real sensor'],['DS18B20','GPIO4 driver in firmware','Needs thermometer'],['LCD1602','Guided state protocol source','Needs 5V level check'],['Direct magnetic','FINAL4 + V6 checks','Needs real clean repeats'],['Displacement','Original v6 profile preserved','Needs current ruler check'],['Empirical viscosity','Held-out fluid model and gates','Needs known-fluid standards'],['Virtual inverse','V6 model preserved','Simulation only'],['Windows launcher','Build and setup scripts','Must be verified on your PC']].map(r=>`<tr><td>${r[0]}</td><td>${r[1]}</td><td>${r[2]}</td></tr>`).join('')}</tbody></table></div>`) }
let analysisRun=null;
function openComparison(id){
 const example=id==='mathlab-11001';
 const modes=[['quick','Quick preview'],['full','Full analysis'],['research','Research methods']];
 modal('Compare models',`<div id="m2" data-id="${esc(id)}">
 ${callout(example?'Synthetic case 11001 · audit only':'Read-only analysis',example?
 'The historical CLI passed millimetres to a metre input. Its weak and energy minima were 1,626 and 1,777 cP. This run uses metres. Physical viscosity is withheld.':
 'These calculations leave the original trial and its quality decision unchanged. Research estimates cannot qualify a fluid.','warn')}
 <div class="controls">${modes.map(([k,v])=>button(v,'analyse-mode',k==='quick'?'primary':'outline',`data-mode="${k}"`)).join('')}
 ${button('Cancel analysis','analyse-stop','outline','disabled')}</div>
 <p class="small muted">Quick checks timing and motion. Full adds inversions and compatibility ranges. Research adds H0, sparse dynamics, synthetic priors and V6 where supported.</p>
 ${example||id.startsWith('water_')?'':`<details class="details advanced-only"><summary>Optional measured setup and reference trials</summary>
 <p class="muted small">Use an independently measured M2 profile. Include the setup ID, calibration ID, evidence, wet dimensions and orientation. See the user guide for field names. Leave blank to compare broad models.</p>
 <div class="form-field"><label>Profile JSON<textarea id="m2-profile" rows="4"></textarea></label>
 <label>Independent known fluids</label><div id="m2-standards" class="small muted">Loading accepted releases…</div></div></details>`}
 <p role="status" id="m2-status"></p><div id="m2-results"></div></div>`);
 $('#m2').closest('.modal').classList.add('analysis-modal');
 const choices=$('#m2-standards');
 if(choices)loadStandards(choices,id);
 runComparison('quick');
}
function toggleComparison(busy){
 document.querySelectorAll('#m2 [data-mode]').forEach(b=>b.disabled=busy);
 const stop=$('#m2 [data-act="analyse-stop"]');
 if(stop)stop.disabled=!busy;
}
async function loadStandards(choices,id){
 try{
   const list=(await api('/experiments')).filter(e=>e.kind==='known'&&e.accepted_count);
   const options=[];
   for(const item of list){
     if(!choices.isConnected)return;
     const group=await api('/experiments/'+item.id);
     if(group.trials.some(t=>t.id===id))continue;
     const eligible=group.trials.filter(t=>t.accepted&&t.source==='physical'&&t.analysis.automated_quality_passed);
     if(!eligible.length)continue;
     options.push(`<label>${esc(item.label)} · ${num(item.reference_cp,3)} cP
       <select><option value="">Exclude</option>${eligible.map(t=>`<option value="${esc(t.id)}">${esc(t.created)} · ${num(t.temperature,2)} °C · ${num(t.features.measured_release_mm,2)} mm</option>`).join('')}</select></label>`);
   }
   choices.innerHTML=options.length?'Choose one trial from each of at least three distinct standards.'+options.join(''):'No eligible independent known-fluid trials here yet.';
 }catch(err){choices.textContent=err.message}
}
async function stopComparison(){
 const run=analysisRun;
 if(!run)return;
 analysisRun=null;
 if(run.job)await api('/analysis/'+run.job+'/cancel','POST',{}).catch(err=>toast(err.message,'error'));
 if($('#m2-status')&&!analysisRun){$('#m2-status').textContent='Analysis cancelled. Recording preserved.';toggleComparison(false)}
}
async function runComparison(mode){
 const area=$('#m2');
 if(!area||analysisRun)return;
 const run=analysisRun={job:null};
 toggleComparison(true);
 $('#m2-status').textContent='Computing '+mode+' analysis locally…';
 $('#m2-results').innerHTML='';
 try{
   const text=$('#m2-profile')?.value.trim();
   const payload={recording:area.dataset.id,mode,profile:mode!=='quick'&&text?JSON.parse(text):null,
     references:mode==='quick'?[]:$$('#m2-standards select').map(s=>s.value).filter(Boolean)};
   let state=await api('/analysis','POST',payload);
   run.job=state.id;
   const url='/analysis/'+state.id;
   if(analysisRun!==run){await api(url+'/cancel','POST',{});return}
   while(['running','queued'].includes(state.status)&&analysisRun===run){
     await new Promise(resolve=>setTimeout(resolve,350));
     state=await api(url);
   }
   if(analysisRun!==run)return;
   if(state.status!=='done')throw Error(state.message||state.status);
   const result=await api(url+'/output/json');
   if(analysisRun!==run||!area.isConnected)return;
   $('#m2-status').textContent=result.mode+' · '+result.source+' · '+num(result.runtime_ms/1000,2)+' s';
   showComparison(result,'/api'+url+'/output/');
   window.mountScientist($('#m2-results'), 'analysis', state.id, '#m2-raw');
 }catch(err){if(analysisRun===run&&area.isConnected)$('#m2-status').textContent='Analysis error · '+err.message}
 finally{if(analysisRun===run){analysisRun=null;toggleComparison(false)}}
}
function showComparison(r,url){
 const p=r.processing,f=p.features,legacy=p.final4;
 const detail=row=>{
   const d=row.diagnostics;
   const view=Object.fromEntries(Object.entries(d).filter(([k])=>!['loss_mu_cP','loss','positive_persistence','negative_persistence'].includes(k)));
   const diagnostics=Object.keys(view).length?`<details><summary>Details</summary><pre>${esc(JSON.stringify(view,null,2))}</pre></details>`:'';
   const band=row.bands_cP||(row.range_cP?[row.range_cP]:[]);
   const span=band.map(pair=>pair.map(x=>num(x,3)).join(' – ')).join(' / ');
   return `<tr><td><b>${esc(row.name)}</b><br>${esc(row.status)}${diagnostics}</td><td>${num(row.candidate_cP,3)}</td><td>${span||'—'}</td>
    <td>${esc(row.flags.map(f=>f.includes('_')?f.toLowerCase().replaceAll('_',' '):f).join(' · ')||row.prerequisites)}</td><td>${num(row.runtime_ms,1)}</td></tr>`;
 };
 const losses=r.rows.filter(row=>row.diagnostics.loss?.length);
 $('#m2-results').innerHTML=`
   ${callout('Physical viscosity withheld',r.reasons.map(s=>s.replaceAll('_',' ').toLowerCase()).join(' · '),'warn')}
   <div class="line-stats"><div class="mini-stat"><span>Magnetic D · FINAL 4</span><strong>${unit(legacy?.observed_decay_index_per_s,'s⁻¹',3)}</strong></div>
   <div class="mini-stat"><span>Same-phase frequency</span><strong>${unit(f?.extrema_hz,'Hz',3)}</strong></div>
   <div class="mini-stat"><span>Normalized E5</span><strong>${unit(p.e5_s,'s',3)}</strong></div></div>
   <h3>Recorded XYZ · counts over seconds</h3><p class="small muted">X in amber · Y in green · Z in blue. Gaps mark invalid readings.</p>
   <div class="plot-box"><canvas id="m2-raw" class="plot"></canvas></div>
   ${p.filtered?`<h3>Normalized response · seconds since release</h3>
   <div class="form-field"><label for="trace-style">Display filter</label><select id="trace-style">
   <option value="overlay">Raw and smoothed</option><option value="raw">Raw chord only</option>
   <option value="unfiltered">Before smoothing</option><option value="filtered">After smoothing</option>
   <option value="compare">Compare before and after smoothing</option></select></div>
   <div class="plot-box"><canvas id="m2-signal" class="plot"></canvas></div>
   <p class="small muted">Amber · raw chord. Blue · weighted grid before smoothing. Green · Savitzky–Golay (9 points, order 3). Display only. ${p.interpolated.filter(Boolean).length} interpolated ticks · ${p.spike_axes.flat().filter(Boolean).length} repaired axis readings · SNR ${num(p.snr,1)}.</p>`:''}
   ${losses.length?`<h3>Loss profile</h3>
    <select class="select" id="m2-loss-select" aria-label="Loss profile method">${losses.map((row,i)=>`<option value="${i}">${esc(row.name)}</option>`).join('')}</select>
    <div class="plot-box"><canvas class="plot" id="m2-loss"></canvas></div>
    <p class="small muted">Horizontal axis · log₁₀ viscosity in cP. Vertical axis · loss above the minimum in units of the method tolerance. The amber line marks the compatibility threshold of 1.</p>`:''}
   <h3>Method comparison</h3><p class="small muted">All candidate values are conditional. Ranges show compatible model bands. Bayesian ranges use heuristic weights. The full loss profiles and masks are included in the JSON.</p>
   <div class="table-wrap m2-methods"><table class="table compact"><thead><tr><th>Method</th><th>Candidate cP</th><th>Range cP</th><th>Checks and requirements</th><th>ms</th></tr></thead><tbody>
   ${r.rows.map(detail).join('')}</tbody></table></div>
   <div class="controls"><a class="btn btn-outline" href="${url}json" download>Download analysis JSON</a><a class="btn btn-outline" href="${url}svg" download>Save plots</a></div>`;
 if(losses.length){
   const picker=$('#m2-loss-select');
   const plotLoss=()=>{
     const d=losses[+picker.value].diagnostics;
     drawPlot('m2-loss',d.loss.map((x,i)=>[Math.log10(d.loss_mu_cP[i]),(x-d.minimum)/d.tolerance,1]),['Relative loss','Threshold'],['#087877','#bc7732']);
   };
   picker.onchange=plotLoss;plotLoss();
 }
 drawPlot('m2-raw',p.raw_time_s.map((t,i)=>[t,...(p.valid[i]?p.xyz_counts[i]:[null,null,null])]),['X','Y','Z'],['#bc7732','#08a991','#4889b3']);
 if(p.filtered){
   const origin=p.raw_time_s[p.onset_index];
   const samples=p.raw_time_s.slice(p.onset_index).map((t,j)=>[t-origin,p.valid[p.onset_index+j]?p.raw_projection[p.onset_index+j]:null,null]);
   const select=$('#trace-style');
   select.onchange=()=>{
    const mode=select.value;
    const showRaw=['overlay','raw'].includes(mode),before=['compare','unfiltered'].includes(mode),after=['compare','overlay','filtered'].includes(mode);
    const data=showRaw?samples.map(row=>[...row,null]):[];
    if(before||after)p.grid_s.forEach((t,i)=>data.push([t,null,before?p.unfiltered[i]:null,after?p.filtered[i]:null]));
    drawPlot('m2-signal',data,['Raw','Before smoothing','Smoothed'],['#bc7732','#4889b3','#087e81']);
   };
   select.onchange();
 }
}
async function act(name,b){switch(name){
 case'analyse-example':case'analyse-record':openComparison(name==='analyse-example'?'mathlab-11001':b.dataset.id);break;
 case'analyse-mode':await runComparison(b.dataset.mode);break;
 case'analyse-stop':await stopComparison();break;
 case'open-connect':await connectModal();break;
 case'run-self-test':await run(()=>instrumentSelfTest());break;
 case'close-modal':modalClose();break;
 case'do-connect':{
   const port=$('#connect-port')?.value;if(!port){toast('No serial port selected. Connect the USB data cable, then retry.','error');break}
   const sent=performance.now();
   let r=await run(()=>api('/connect','POST',{port}));if(r){observedAt=sent;S.status=r;S.sensorSamples=[];S.sensorSnap=null;if(S.experimentId)S.wizardStep=1;modalClose();if(r.connection_message)toast(r.connection_message,'warn');else toast('Connection established and handshake verified','success');render()}break;}
 case'demo-connect':{
   const sent=performance.now();
   let r=await run(()=>api('/connect','POST',{port:'DEMO'}));if(r){observedAt=sent;S.status=r;S.sensorSamples=[];S.sensorSnap=null;if(S.experimentId)S.wizardStep=1;modalClose();toast('DEMO connected · all readings synthetic','success');render()}break;}
 case'do-disconnect':{
   if(!S.status.demo&&!confirm('Disconnect this board? Leave it powered for buffer recovery. References will expire.'))break;
   let r=await run(()=>api('/disconnect','POST',{}));if(r){S.status=r;S.sensorSnap=null;if(S.experimentId)S.wizardStep=1;modalClose();render()}break;}
 case'new-session':
   if(S.status?.busy)break;
   await api('/reset-step','POST',{});
   S.experimentId=null;S.exp=null;S.wizardStep=0;render();break;
 case'flow-create':case'create-sample':{
   const data=pickFormValues();
   if(data.method==='displacement'&&name==='flow-create'){toast('Use buffered equilibrium steps for calibrated displacement. Guided continuous recording uses magnetic counts.','warn');break}
   if(data.method==='displacement'&&!data.ruler_revision){toast('Select a matching approved ruler or use Direct magnetic.','error');$('#sample-ruler').focus();break}
   if(!($('#sample-density').valueAsNumber>0&&$('#sample-density').valueAsNumber<2500)){toast('Enter the independently measured density in kg/m³. For Demo try 1000.','error');$('#sample-density').focus();break}
   const invalid=$('#view input:invalid');
   if(invalid){invalid.reportValidity();break}
   if(!data.name){toast('Give this sample a short name','error');break}
   if(data.kind==='known'&&!data.reference_source.trim()){toast('Name the independent reference source.','error');$('#reference-source').focus();break}
   if(data.kind==='known'&&!data.reference_cp){toast('Enter the independently known viscosity before calibration','error');break}
   if(data.release_mm>=30&&!confirm('Have you checked clearance, immersion and full-travel field for this large stroke?'))break;
   const r=await run(()=>api('/experiments','POST',data));
   if(r){
     if(name==='flow-create'){
       await beginWorkflow(r.id,{duration_s:300,pre_s:2,post_s:data.post_seconds,stop_after_mark:true});
       break;
     }
     $('#toast').className='toast';
     S.holdError='';S.holdWarning=false;S.experimentId=r.id;S.wizardStep=1;S.status=await api('/reset-step','POST',{experiment_id:r.id});
     await refreshData();await render();
   }
   break;}
 case'back-step':{
   S.holdError='';S.holdWarning=false;
   const leaveSample=S.wizardStep===1;
   S.status=await api('/reset-step','POST',{});
   if(leaveSample){S.experimentId=null;S.exp=null;S.wizardStep=0}
   else S.wizardStep=1;
   await render();break;}
 case'motion-copy':{
   const e=S.exp?.experiment,st=S.status;
   if(!e||st?.busy||st?.can_recover||!st?.identity?.capabilities?.includes('MOTION1'))break;
   if(!confirm('Prepare a separate direct magnetic test with the same sample details? This clears unsaved static holds. Saved trials remain unchanged.'))break;
   const m=e.metadata;
   const copy=await run(()=>api('/experiments','POST',{
     name:e.label.slice(0,78)+' · timed',kind:e.kind,fluid:e.fluid,apparatus:e.apparatus,
     density:e.density,density_uncertainty:m.density_uncertainty,temperature:e.temperature,
     reference_cp:e.reference_cp,reference_source:e.reference_source,notes:m.notes,
     release_mm:m.release_mm,target_trials:e.target_trials,post_seconds:20,method:'direct',enhanced:false
   }));
   if(!copy)break;
   S.experimentId=copy.id;S.wizardStep=1;S.holdError='';S.holdWarning=false;
   S.status=await api('/reset-step','POST',{experiment_id:copy.id});
   await refreshData();await render();$('#motion-mm')?.focus();break;
 }
 case'hold-continuous':{
   if(!S.experimentId||!S.holdError||!confirm('Start continuous recording with fresh markers? Return to equilibrium first. This replaces the current unsaved reference sequence.'))break;
   await beginWorkflow(S.experimentId,{duration_s:300,pre_s:2,post_s:S.exp.experiment.metadata.post_seconds||20,stop_after_mark:true});
   S.holdError='';S.holdWarning=false;
   break;}
 case'set-equilibrium':case'save-negative':case'return-zero':case'save-stretch':{
   const op={'set-equilibrium':'EQ','save-negative':'NEG','return-zero':'RETURN','save-stretch':'STRETCH'}[name];
   const mm=Number($('#hold-stretch')?.value||0);
   if(['NEG','STRETCH'].includes(op)&&!(mm>=4&&mm<=45)){
     toast('Measure and enter the held distance, from 4 to 45 mm.','error');break;
   }
   const result=await settledRequest('/reference',{step:op,experiment_id:S.experimentId,stretch_mm:mm},b);
   if(result){
     S.status=result.state;observedAt=performance.now();S.wizardStep=op==='STRETCH'?3:2;
     S.holdWarning=Boolean(result.diagnostic_hold||(op!=='EQ'&&S.holdWarning));
     if(result.raw_hold)toast(result.hold_message,'success');
     else if(result.hold_message&&/advisory/.test(result.hold_message))toast(result.hold_message,'warn');
     else if(result.strong_field)toast('Strong field advisory. Review the sensor gap before interpreting the signal.','warn');
     else if(result.window_verified)toast('Saved and verified all 80 readings. Maximum SD '+num(Math.max(...result.sd),1)+' counts.','success');
   }
   else{
     const sent=performance.now();S.status=await api('/status');observedAt=sent;
     S.wizardStep=S.status.next_reference==='EQ'?1:2;
     if(S.wizardStep===1)S.holdWarning=false;
   }
   await render();
   if(!result)$('#motion-mm, [data-act="motion-copy"], [data-act="hold-continuous"]')?.scrollIntoView({block:'center'});
   if(!result&&S.status.next_reference===op&&$('#hold-stretch'))$('#hold-stretch').value=String(mm);
   if(!result&&op==='STRETCH'&&$('#motion-mm'))$('#motion-mm').value=String(mm);
   break;}
 case'motion-review':case'motion-ai':case'motion-compact':
   await motionReview(b.dataset.id,name!=='motion-review',name==='motion-compact');break;
 case'guided-stretch':case'guided-release':{
   const st=S.status,r=st.raw,stretch=name==='guided-stretch',mark=$('#motion-mm');
   if(!st.pc_release||!r?.steps||st.current_experiment!==S.experimentId||packetAge(st)>=1.2){
     toast('Wait for fresh readings before continuing.','warn');break;
   }
   if(stretch&&!mark.reportValidity())break;
   const command={experiment_id:S.experimentId,boot_id:r.boot_id,recording_id:r.recording_id,action:stretch?'stretch':'release'};
   if(stretch)Object.assign(command,{measured_mm:mark.valueAsNumber,auto_release:$('#auto-release').checked});
   b.dataset.pending='1';
   try{
     await api('/motion/step','POST',command);
     $('#capture-state').textContent='Keep holding while the sensor checks the position.';
   }finally{delete b.dataset.pending}
   break;}
 case'guided-start':case'smart-start':case'motion-start':case'start-capture':case'recover-capture':{
   if(!S.experimentId||S.status?.busy)break;
   const recover=name==='recover-capture';
   if(recover&&!confirm('Download the saved buffer for this sample? Unmatched recordings stay diagnostic only.'))break;
   const guided=name==='guided-start',smart=guided||name==='smart-start',moving=smart||name==='motion-start',mark=moving?$('#motion-mm'):null;
   if(moving&&!guided&&(!mark.reportValidity()||((S.holdError||mark.valueAsNumber>=30)&&!confirm('Return the ball to rest. Check immersion and clearance. Start a fresh continuous attempt now? Unsaved static holds will be replaced.'))))break;
   if(guided){b.textContent='Starting equilibrium…';S.holdError=''}
   const r=moving?await run(()=>api('/motion','POST',{experiment_id:S.experimentId,...(guided?{guided:true}:{measured_mm:mark.value}),continuous:smart})):recover?await run(()=>api('/recover','POST',{experiment_id:S.experimentId})):await settledRequest('/capture',{experiment_id:S.experimentId},b);
   if(!r){
     const sent=performance.now();S.status=await api('/status');observedAt=sent;
     S.awaitingCapture=!!(guided&&S.status.pc_release&&S.status.current_experiment===S.experimentId);
     S.wizardStep=S.awaitingCapture||S.status.next_reference==='ARM'?3:1;
     await render();break
   }
   S.status=r.state||await api('/status');
   if(moving){S.holdError='';S.holdWarning=false}
   S.awaitingCapture=r.status!=='already_saved';
   S.wizardStep=S.awaitingCapture?3:4;
   await render();
   if(S.status.pc_release&&!guided)$('#capture-state')?.scrollIntoView({block:'center'});
   break;}
 case'cancel-capture':
   if(confirm('Stop this release and retain the available data as an incomplete attempt?')){
     const state=await run(()=>api('/cancel','POST',{}));
     if(state){S.status=state;toast('Stopping and preserving the available data.')}
   }
   break;
 case'next-release':{
   S.holdError='';S.holdWarning=false;
   S.wizardStep=1;lastTrialSeen=S.status?.last_trial;
   const completed=(b.dataset.motion?S.exp.trials.filter(t=>t.analysis?.motion).length:S.status.demo?S.exp.practice_completed:S.exp.accepted)+1;
   await run(()=>api('/ui','POST',{screen:'TRIAL',args:[Math.min(S.exp.target,completed),S.exp.target]}));
   render();break;}
 case'preprocess':await inspectPreprocessing(b);break;
 case'refine-signal':await inspectPreprocessing(b.closest('.preprocessing').querySelector('[data-act="preprocess"]'),b.dataset.quick);break;
 case'replay-water':case'replay-trial':{
   const id=name==='replay-water'?$('#replay-file').value:b.dataset.id;
   const r=await run(()=>api('/replay/'+encodeURIComponent(id)));
   if(!r)break;
   const synthetic=r.origin==='synthetic';
   modal('Replay · '+esc(r.name),`${callout(synthetic?'Synthetic waveform · audit only':'Recorded source · '+r.origin,r.note,'warn')}
     ${historicalEvidence(r.evidence)}
     ${r.archive?`<p class="small">Verified against M7 · ${esc(r.archive.filename)} · source time in ${esc(r.archive.time_unit)} · plot in seconds.
     ${synthetic?'The download includes the original simulation metadata.':''}</p>`:''}
     ${preprocessingPanel('/trials/'+encodeURIComponent(id))}
     ${button('Compare models','analyse-record','outline',`data-id="${esc(id)}"`)}<h3>Raw XYZ · counts vs seconds from first sample</h3>
     <div class="plot-box"><canvas class="plot" id="replay-raw"></canvas></div>
     <p class="muted small">X · amber &nbsp; Y · green &nbsp; Z · blue &nbsp; ${r.raw.length} ${synthetic?'simulated':'recorded'} samples</p>
     ${r.derived.length?'<h3>Processed projection · seconds from release</h3><div class="plot-box"><canvas class="plot" id="replay-derived"></canvas></div>':''}`);
   drawPlot('replay-raw',r.raw,['X','Y','Z'],['#bc7732','#08a991','#4889b3']);
   drawPlot('replay-derived',r.derived);
   break;}
 case'show-experiment':S.experimentFocus=S.experimentId;S.trialFocus=null;await refreshData();navigate('history');break;
 case'export-current':if(S.experimentId)window.open('/api/experiments/'+S.experimentId+'/export','_blank');break;
 case'train-fluid-model':{
   if(S.exp?.experiment?.apparatus.startsWith('rig-')){localStorage.setItem('vs_m3_setup',S.exp.experiment.apparatus);location.href='/web/hub.html#campaigns';break}
   let r=await run(()=>api('/fluid-models/train','POST',{apparatus:'prototype-1'}));if(r){await refreshData();$('#inference-result').style.display='block';$('#inference-result').innerHTML=`<div><strong>${esc(r.state)}</strong><p>${esc(r.interpretation)} · ${r.metrics.groups} fluid groups · median leave-one-fluid-out relative error ${r.metrics.median_holdout_relative_error===null?'unavailable':num(100*r.metrics.median_holdout_relative_error,1)+'%'}.</p></div>`;toast('Reference model assessment completed','success')}break;}
 case'infer-current':{
   if(S.exp?.experiment?.apparatus.startsWith('rig-')){localStorage.setItem('vs_m3_setup',S.exp.experiment.apparatus);location.href='/web/hub.html#samples';break}
   let r=await run(()=>api('/infer','POST',{experiment_id:S.experimentId}));if(r){S.inference=r;let el=$('#inference-result');el.style.display='flex';el.innerHTML=`<div><strong>${esc(r.status)}</strong><p>${r.status==='CALIBRATED_ESTIMATE'?`Dynamic μ = ${cp(r.dynamic_viscosity_cP)} cP · Kinematic ν = ${cp(r.kinematic_viscosity_cSt)} cSt · Indicative validation/repeat variation ${num(100*r.indicative_error_fraction,1)}%.`:esc(r.message)}</p>${r.status==='CALIBRATED_ESTIMATE'?button('Send approved result to LCD','display-result','outline'):''}</div>`;}break;}
 case'display-result':{
   let r=await run(()=>api('/approved-lcd-result','POST',{experiment_id:S.experimentId}));if(r)toast('Validated empirical result sent to LCD','success');break;}
 case'v6-check':{
   const last=S.exp?.trials?.at(-1);if(!last){toast('Save a buffered release first.','error');break}
   const requirements=await run(()=>api('/trials/'+encodeURIComponent(last.id)+'/v6-requirements'));
   if(requirements)modal('V6 inputs · latest release',v6Requirements(requirements));
   break;}
 case'virtual-last':{
   const last=S.exp?.trials?.at(-1);if(!last){toast('Record a trial before running the virtual model','error');break}
   let r=await run(()=>api('/virtual-inverse','POST',{trial_id:last.id}));if(r){S.virtualJob=r.job;let el=$('#inference-result');if(el){el.style.display='flex';el.innerHTML='<div><strong>Physics job queued</strong><p>V6 simulations may take a while. This does not produce a validated physical viscosity.</p></div>'}
    await virtualPoll(r.job)}break;}
 case'flow-choose':await chooseWorkflow();break;
 case'flow-new':modalClose();S.experimentId=null;S.exp=null;S.wizardStep=0;S.kind='unknown';navigate('test');break;
 case'flow-start':await beginWorkflow($('#flow-sample').value,capturePlan);break;
 case'flow-repeat':{
   const r=S.status.raw;
   await beginWorkflow(r.receipt.workflow.experiment_id,r.receipt.capture_plan.plan,
       {boot_id:r.boot_id,recording_id:r.recording_id});break;}
 case'flow-review':await reviewWorkflow(Number(b.dataset.boot),Number(b.dataset.rid));break;
 case'flow-cue':{
   const r=S.status.raw,at=performance.now();
   const result=await api('/raw/mark','POST',{boot_id:r.boot_id,recording_id:r.recording_id,label:'CUE'});
   if(result.cue_ready&&performance.now()-at<800&&r.recording_id===S.status.raw?.recording_id&&
      r.boot_id===S.status.raw?.boot_id&&S.status.raw?.cue_ready&&S.status.raw.active){
     cueUntil=performance.now()+1800;refreshRawPanel();
     setTimeout(()=>{cueUntil=0;refreshRawPanel()},1800);
   }else toast('Cue expired. Check recording progress.','warn');
   break;}
 case'raw-archives':await evidenceList();break;
 case'raw-options':recordingOptions();break;
 case'raw-options-save':applyRecordingOptions();break;
 case'release-review':await openRelease(Number(b.dataset.boot),Number(b.dataset.rid));break;
 case'release-jump':case'release-save':case'release-none':case'release-preview':await editRelease(name,b);break;
 case'raw-prefix':case'raw-power':{
   const result=await api('/raw/'+b.dataset.boot+'/'+b.dataset.rid+'/prefix','POST',{power_lost:name==='raw-power'});
   await evidenceList();toast(result.rows+' saved rows verified. The recording remains incomplete.','warn');break;}
 case'ref-review':await openReferences(Number(b.dataset.boot),Number(b.dataset.rid));break;
 case'ref-inspect':case'ref-preview':case'ref-save':await editReference(name,b);break;
 case'mark-eq':case'mark-hold':case'mark-negative':case'mark-release':{
   const r=S.status.raw;
   const label={'mark-eq':'EQUILIBRIUM','mark-hold':'HOLD','mark-negative':'HOLD','mark-release':'RELEASE'}[name];
   const reference=label==='HOLD'?{side:name==='mark-negative'?'negative':'positive'}:undefined;
   const mm=$('#flow-mm');
   if(reference&&mm){
     if(mm.validity.badInput||mm.value!==''&&!(mm.valueAsNumber>0))return toast('Enter a positive ruler reading or leave it blank.','warn');
     if(mm.value!=='')reference.distance_mm=mm.valueAsNumber;
   }
   const event=await api('/raw/mark','POST',{boot_id:r.boot_id,recording_id:r.recording_id,label,reference});
   cueUntil=0;
   if(mm&&label!=='RELEASE')mm.value='';
   toast(label+' marked · '+event.committed_rows+' rows committed before marker','success');
   if(event.reference){
     try{
       const report=await api(refPath(r.boot_id,r.recording_id));
       const result=report.references.find(x=>x.id===event.reference.id);
       if(result)toast(referenceSummary(result)+(result.xyz?' · XYZ '+refVector(result.xyz):' · Review references'),result.status==='estimated'?'success':'warn');
     }catch{toast('Mark saved. Reopen reference review to check the estimate.','warn')}
   }
   break;}
 case'raw-start':case'raw-stop':case'raw-resume':{
   const r=S.status.raw;
   if(!r)break;
   const key={boot_id:r.boot_id,recording_id:r.recording_id+(name==='raw-start'?1:0)};
   if(name==='raw-start')key.plan=capturePlan;
   const sent=performance.now();
   const state=await run(()=>api('/raw/'+name.slice(4),'POST',key));
   if(state){
     S.status=state;observedAt=sent;S.sensorSamples=[];S.sensorSnap=null;
     updateChrome();updateLiveBits();
     const panel=$('#raw-panel');if(panel){panel.innerHTML=rawPanel();delete panel.dataset.rendered}
   }
   break;}
 case'ruler-snapshot':{
   const distance=$('#ruler-distance').value,purpose=$('#ruler-purpose').value;
   const r=await run(()=>api('/sensor-snapshot','POST',{n:10}));
   if(r&&S.page==='sensor'){S.sensorSnap=r;toast('Magnetic snapshot collected','success');await render();$('#ruler-distance').value=distance;$('#ruler-purpose').value=purpose}break;}
 case'ruler-save':{
   if(S.status.demo){toast('Demo readings cannot supply physical ruler points.','warn');break}
   if(!S.sensorSnap){toast('Capture current sensor readings first','error');break}
   const z=$('#ruler-distance')?.valueAsNumber;const role=$('#ruler-purpose')?.value;
   if(!Number.isFinite(z)||z<0||z>300){toast('Enter a physical ruler position between 0 and 300 mm','error');break}
   const p=S.profiles.find(p=>p.id===S.selectedProfile);
   let r=await run(()=>api('/calibration/point','POST',{profile_id:S.selectedProfile,z_mm:z,xyz:S.sensorSnap.xyz,sd:S.sensorSnap.sd,role,geometry:p.geometry}));if(r){S.rulerLast=r;S.sensorSnap=null;toast(role==='candidate'?'Immutable candidate point added':'Independent ruler check saved','success');render()}break;}
 case'ruler-match':{
   if(!S.sensorSnap){toast('Capture a magnetic snapshot first, then enter an actual ruler position.','error');break}
   const z=$('#ruler-distance')?.valueAsNumber;
   if(!Number.isFinite(z)||z<0||z>300){toast('Enter your known physical ruler Z position (0–300 mm).','error');break}
   const r=await run(()=>api('/calibration/compatibility','POST',{z_mm:z,xyz:S.sensorSnap.xyz,sd:S.sensorSnap.sd}));
   if(r){const matches=r.ranked_sources.slice(0,8);modal('Which existing calibration resembles this reading?',
     `${callout('Historical sources compared, not merged','A single ruler point cannot prove full compatibility. Compare several withheld positions and check the apparatus geometry.','warn')}`+
     `<div class="table-wrap"><table class="table"><thead><tr><th>Measured source</th><th>XYZ disagreement</th><th>Verdict</th></tr></thead><tbody>${matches.map(m=>`<tr><td>${esc(m.name)}</td><td>${num(m.disagreement_counts,1)} counts</td><td>${m.possible_match?'Candidate to verify':'Likely changed geometry'}</td></tr>`).join('')}</tbody></table></div>`+
     `<p class="helptext">${esc(r.required_next_step)}</p>`);
   }break;}
 case'profile-details':await run(()=>profileDetails(b.dataset.id));break;
 case'compare-sources':await run(()=>compareSources());break;
 case'evaluate-comparison':{
   const a=$('#compare-one')?.value;const c=$('#compare-two')?.value;
   if(a===c){toast('Select two different datasets','error');break}
   const ret=await run(()=>api('/calibration/compare','POST',{first:a,second:c}));if(ret){$('#compare-result').innerHTML=`${callout(ret.conclusion,'Overlapping ruler positions: '+ret.overlap+' · median XYZ vector difference: '+(ret.median_difference_counts===null?'not measurable':num(ret.median_difference_counts,2)+' counts'),ret.median_difference_counts>350?'warn':'')}`;}break;}
 case'preview-dataset':await run(()=>datasetPreview(b.dataset.id));break;
 case'import-dataset':{
   let m=S.datasetPreview?.catalog;if(!m)break;const geom=$('#dataset-geometry')?.value.trim();if(!geom){toast('Specify physical geometry ID before importing','error');break}
   let ret=await run(()=>api('/calibration/import','POST',{dataset:m.id,geometry:geom}));if(ret){modalClose();await refreshData();toast('Measured archive imported as separate inactive candidate','success');render()}break;}
 case'create-revision':{
   const ids=$$('.candidate-check:checked').map(x=>x.value);
   if(!ids.length){toast('Capture and select a new measured candidate point first','error');break}
   let ret=await run(()=>api('/calibration/revision','POST',{profile_id:b.dataset.id,point_ids:ids}));if(ret){modalClose();await refreshData();toast('New revision created; old model remains recoverable','success');render()}break;}
 case'activate-profile':{
   const ack=$('#profile-ack')?.checked;
   if(!ack){toast('Confirm the physical geometry matches before activation','error');break}
   let ret=await run(()=>api('/calibration/activate','POST',{profile_id:b.dataset.id,ack_geometry:ack}));if(ret){modalClose();S.selectedProfile=ret.id;await refreshData();toast('Ruler-verified profile activated','success');render()}break;}
 case'sim-run':{
   const ids={'k':'sim-k','mass_kg':'sim-mass','radius_mm':'sim-radius','density':'sim-rho','mu_cp':'sim-mu','amplitude_mm':'sim-amp','dry_c':'sim-c0','friction_n':'sim-friction','drag_multiplier':'sim-drag','added_mass':'sim-added'};
   const vals={...S.simulationSettings};for(let [key,id] of Object.entries(ids)){const el=document.getElementById(id);if(el)vals[key]=+el.value}
   for(const id of Object.values(ids)){const el=document.getElementById(id);if(el&&(!el.value||!el.checkValidity())){toast('Enter a value in the stated range before running the simulation.','error');el.focus();return}}
   if(await simulateRequest(vals)&&S.page==='simulation'){render();toast('Conditional physics model integrated','success')}break;}
 case'sim-play':if(!S.simulation){toast('Wait for the simulation or press Run to retry.');break}S.simulationRun=!S.simulationRun;if(S.simulationRun){if(S.simulationFrame>=S.simulation.series.length-1)S.simulationFrame=0;startAnimation()}b.textContent=S.simulationRun?'Pause':'Play';break;
 case'sim-restart':S.simulationFrame=0;S.simulationRun=false;cancelAnimationFrame(frameReq);drawMechanical();b.textContent='Restart';if($('[data-act="sim-play"]'))$('[data-act="sim-play"]').textContent='Play';break;
 case'view-experiment':S.experimentFocus=b.dataset.id;S.trialFocus=null;render();break;
 case'resume-experiment':{
   const id=b.dataset.id;let existing=await run(()=>api('/experiments/'+id));if(!existing)break;
   const kind=existing.experiment.kind;
   S.kind=kind;S.experimentId=id;S.exp=existing;
   S.wizardStep=S.status.busy&&S.status.current_experiment===id?3:(existing.complete||existing.practice_completed>=existing.experiment.target_trials)?4:1;
   S.awaitingCapture=S.wizardStep===3;
   if(!S.status.busy)S.status=await api('/reset-step','POST',{});
   navigate(kind==='known'?'known':'test');toast(S.wizardStep===4?'Sample restored for review.':'Sample restored. Start the next release from equilibrium.','success');break;}
 case'compare-history':await historyComparison(b.dataset.id);break;
 case'close-history':S.experimentFocus=null;S.trialFocus=null;render();break;
 case'view-trial':S.trialFocus=await api('/trials/'+b.dataset.id);render();break;
 case'close-trial':S.trialFocus=null;render();break;
 case'export-focused':if(S.experimentFocus)window.open('/api/experiments/'+S.experimentFocus+'/export','_blank');break;
 case'save-apparatus':{
   const data={id:'prototype-1',name:'VibraSense spring and sphere',k:+$('#app-k')?.value,mass_kg:$('#app-mass')?.value||null,
     radius_m:$('#app-radius')?.value||null,vessel_mm:$('#app-vessel')?.value||null,geometry:$('#app-geometry')?.value||'current_unverified'};
   let ret=await run(()=>api('/apparatus','POST',data));if(ret){await refreshData();toast('Apparatus configuration saved','success');render()}break;}
 case'backup-full':window.open('/api/backup/full','_blank');toast('Creating a backup ZIP containing your database and original experiment recordings.','success');break;
 case'backup-db':{
   let ret=await run(()=>api('/backup','POST',{}));if(ret)modal('Database backup saved',`<p class="muted">${esc(ret.path)}</p><p class="small muted" style="margin-top:8px">Backups are separate from the application release and preserve current database state.</p>`);break;}
 case'show-verification':await run(()=>verificationModal());break;
 case'lcd-preview':lcdPreview();break;
 case'lcd-prev':lcdStep(-1);break;
 case'lcd-next':lcdStep(1);break;
 case'go-test':navigate('test');break;
 case'go-sensor':navigate('sensor');break;
 case'go-library':navigate('library');break;
 case'go-history':navigate('history');break;
 case'go-advanced':navigate('advanced');break;
 case'go-simulation':navigate('simulation');break;
 default:console.warn('Unhandled action',name);}
}
async function virtualPoll(job){for(let attempt=0;attempt<100;attempt++){
 await new Promise(r=>setTimeout(r,1200));let state=await api('/virtual-inverse/'+job).catch(e=>({status:'error',message:e.message}));let el=$('#inference-result');
 if(el){el.style.display='flex';let v=state.result?.viscosity,p=v?.preferred;
  el.innerHTML=`<div><strong>${esc(state.status)} · simulation-based only</strong><p>${state.status==='done'?(p?`Closest virtual candidate ${cp(p.candidate_cP)} cP, compatible range ${cp(p.compatible_cP[0])}–${cp(p.compatible_cP[1])} cP. This interval is not a confidence interval; ${v.ambiguous?'AMBIGUOUS':'still not an independently calibrated result'}.`:'No compatible physics candidate; do not report viscosity.'):esc(state.message)}</p></div>`}
 if(state.status==='done'||state.status==='error')break;}}

// One delegated listener for the whole interface, preventing stale controls after a wizard render.
document.addEventListener('click',async e=>{
 if((S.status?.busy||guideActions)&&e.target.closest('a[href^="/web/"]')){e.preventDefault();toast('Finish or stop the release before switching screens.','warn');return}
 const b=e.target.closest('[data-act],[data-page]');if(!b)return;
 if(b.dataset.page){
   if(!S.status?.busy&&!guideActions){
     if(b.dataset.page==='exhibition')exhibition.reset()
     if(b.dataset.page==='test'&&S.exp?.experiment?.metadata?.studio){
       S.experimentId=null;S.exp=null;S.wizardStep=0
     }
   }
   navigate(b.dataset.page);return
 }
 if(b.dataset.act==='open-connect')keepForm()
 if(b.dataset.act){
   if(b.disabled)return;
   e.preventDefault();
   if(needsStatus.has(b.dataset.act)&&connectionState(S.status)!=='connected'){
     toast(readings().message,'warn');return;
   }
   const opensDialog=!$('.modal');
   b.disabled=true;
   const changesGuide=guideTransitions.has(b.dataset.act);
   const peers=changesGuide?$$('#view [data-act]:enabled').filter(x=>guideTransitions.has(x.dataset.act)):[];
   if(changesGuide){
     guideEpoch++;guideActions++;
     peers.forEach(x=>x.disabled=true);
     $('#view').setAttribute('aria-busy','true');
   }
   try{await act(b.dataset.act,b)}catch(err){console.error(err);toast(err.message||String(err),'error')}
   finally{
     if(changesGuide){
       guideActions--;
       peers.forEach(x=>{if(x.isConnected)x.disabled=false});
       $('#view').removeAttribute('aria-busy');
     }
     if(b.isConnected){b.disabled=false;if(opensDialog&&$('.modal'))previousFocus=b}
   }
 }
});
document.addEventListener('change',e=>{
 if(['sample-method','sample-trials'].includes(e.target.id))$('#analysis-settings').classList.toggle('advanced-only',$('#sample-method').value==='direct'&&$('#sample-trials').value==='5');
 if(e.target.id==='result-sample'&&e.target.value!==S.experimentFocus){S.experimentFocus=e.target.value;S.trialFocus=null;render()}
 if($('#sample-method')&&['sample-apparatus','sample-method'].includes(e.target.id))sampleRulerOptions();
 if(e.target.id==='live-ruler'){e.target.next=0;updateRulerPreview(false);updateRulerPreview(readings().ok)}
 if(e.target.id==='sample-mode'){
   S.kind=e.target.value;
   navigate(S.kind==='known'?'known':'test');
 }
 if(e.target.id==='sensor-profile'){S.selectedProfile=e.target.value;S.sensorSnap=null;S.rulerLast=null;render()}
 if(e.target.id==='library-category'){S.libraryCategory=e.target.value;render()}});
document.addEventListener('keydown',e=>{if(e.target.id==='library-search'&&e.key==='Enter'){S.librarySearch=e.target.value;render()}
 if(e.key==='Escape')modalClose();
 if(e.key==='Tab'&&$('.modal')){
  const items=$$('.modal :is(button:enabled,input:enabled,textarea:enabled,select:enabled,a[href],summary)').filter(x=>x.getClientRects().length);
  const edge=e.shiftKey?items[0]:items.at(-1);
  if(document.activeElement===edge||!$('.modal').contains(document.activeElement)){e.preventDefault();(e.shiftKey?items.at(-1):items[0])?.focus()}
 }});
window.addEventListener('hashchange',()=>{let page=location.hash.replace('#','');if(page&&page!==S.page&&['home','classic','records','sample','calibrate','handbook','exhibition','test','known','sensor','library','simulation','history','results','scientist','advanced'].includes(page))navigate(page)});

// A cold or interrupted first request must never leave the capture monitor stopped.
async function firstStatus(){
 const root=$('#app');
 root.inert=true;
 try{
   for(;;){
     const sent=performance.now();
     try{
       const status=await api('/status','GET',undefined,12000);
       observedAt=sent;
       return status;
     }catch{
       $('#view').innerHTML=callout('Reconnecting to Studio','Keep the launcher open and the board powered. Retrying the local connection…','warn');
       await new Promise(resolve=>setTimeout(resolve,1200));
     }
   }
 }finally{root.inert=false}
}
(async()=>{try{S.status=await firstStatus();await refreshData();S.selectedProfile=S.profiles.find(p=>p.active)?.id||'historic-v6';
 const page=location.hash.replace('#','');if(['home','classic','records','sample','calibrate','handbook','exhibition','test','known','sensor','library','simulation','history','results','scientist','advanced'].includes(page)){S.page=page;if(page==='known')S.kind='known';if(page==='test')S.kind='unknown'}
 const campaign=new URLSearchParams(location.search).get('campaign');
 if(['known','unknown','air','blind'].includes(campaign)){S.kind=campaign;S.page=campaign==='known'?'known':'test'}
 if(S.status.raw?.active){
   S.page='sensor';location.hash='#sensor';
 }else if(S.status.busy && S.status.current_experiment){
   S.experimentId=S.status.current_experiment;
   S.exp=await api('/experiments/'+S.experimentId);
   S.kind=S.exp.experiment.kind;
   S.page=S.kind==='known'?'known':'test';
   S.awaitingCapture=true;
   S.wizardStep=3;
   location.hash='#'+S.page;
 }
 render();setInterval(()=>{
   // Expire the display even when a request or a guided action is still pending.
   if(S.status?.connected&&statusAge(S.status)>2){updateChrome();updateLiveBits()}
   poll();
 },400);poll();}catch(err){console.error(err);$('#view').innerHTML=`<div class="card"><h2>Startup needs attention</h2><p>${esc(err.message)}</p><p>Please restart the local launcher and verify the Python dependencies.</p></div>`}})();
