'use strict';

function magneticPanel(){
 const byId=id=>document.getElementById(id);
 const controls={},vectors={};
 function input(parent,key,label,initial=0,min=-180,max=180){
  const wrap=document.createElement('label'),el=document.createElement('input');
  wrap.textContent=label;
  el.id='mag-'+key;el.type='number';el.step='any';el.min=min;el.max=max;
  el.required=initial!==null;el.defaultValue=initial??'';
  if(!el.required)el.placeholder='Optional';
  wrap.append(el);parent.append(wrap);
  return el;
 }
 function scalar(group,key,label,...limits){
  controls[key]=input(byId(group),key,label,...limits);
 }
 scalar('strength','moment_am2','Moment (A·m²)',null,1e-12,1e6);
 scalar('strength','limit_ut','Axis limit (±µT)',null,1e-9,1e9);
 scalar('angles','magnet_tilt_deg','Magnet tilt (°)',0,0);
 scalar('angles','magnet_azimuth_deg','Azimuth (°)');
 scalar('angles','sensor_roll_deg','Sensor roll (°)');
 scalar('angles','sensor_pitch_deg','Sensor pitch (°)');
 const releaseKeys=['release_early_ms','release_late_ms'];
 scalar('releaseInputs',releaseKeys[0],'Early bound (ms)',0,0,2000);
 scalar('releaseInputs',releaseKeys[1],'Late bound (ms)',0,0,2000);
 for(const key of releaseKeys)controls[key].step='0.001';
 scalar('conversionInputs','conversion_hz','Conversion rate (Hz)',0,0,200);
 controls.conversion_hz.step='1';
 scalar('conversionInputs','conversion_loss_pct','Loss per conversion (%)',0,0,100);
 scalar('jitterInputs','jitter_us','Maximum shift (±µs)',0,0,19999);
 controls.jitter_us.step='1';
 controls.jitter_us.setAttribute('aria-describedby','jitterLimit');
 scalar('handInputs','hand_peak_mm','Signed shift (mm)',0,-45,45);
 scalar('handInputs','hand_duration_s','Movement time (s)',.4,0,2);
 scalar('handInputs','hand_lead_s','Final hold (s)',.5,0,2);
 const orientationAxis=byId('mag-orientation_axis');
 scalar('orientationInputs','orientation_peak_deg','Signed peak (°)');
 scalar('orientationInputs','orientation_hz','Frequency (Hz)',1,0,100);
 scalar('lateralInputs','lateral_x_mm','Peak X (mm)',0,-300,300);
 scalar('lateralInputs','lateral_y_mm','Peak Y (mm)',0,-300,300);
 scalar('lateralInputs','lateral_hz','Frequency (Hz)',1,0,100);
 scalar('uncertainties','orientation_error_deg','Angle bound (°)',0,0);
 scalar('uncertainties','field_error_ut','XYZ error (µT)',0,0,1e9);
 scalar('uncertainties','separation_mm','Test spacing (mm)',1,.001,90);
 const driftKeys=['drift_normalized_per_s','drift_ut_per_s'];
 for(const [key,label] of [['background_ut','World background (µT)'],['bias_ut','Sensor bias (µT)'],
    [driftKeys[0],'Synthetic sensor drift (normalized/s)'],[driftKeys[1],'Synthetic sensor drift (µT/s)']]){
  const box=document.createElement('fieldset'),name=document.createElement('legend'),row=document.createElement('div');
  name.textContent=label;row.className='fields';box.append(name,row);byId('vectors').append(box);
  vectors[key]=['X','Y','Z'].map(axis=>input(row,key+'-'+axis,axis,0,-1e9,1e9));
 }
 const dimensional=[controls.limit_ut,controls.field_error_ut,...vectors.background_ut,...vectors.bias_ut];
 const clipping=byId('mag-clipping');
 function sync(){
  controls.conversion_loss_pct.disabled=!(controls.conversion_hz.valueAsNumber>0);
  const relative=controls.moment_am2.value==='';
  for(const el of dimensional)el.disabled=relative;
  clipping.disabled=relative||!controls.moment_am2.validity.valid||
   controls.limit_ut.value===''||!controls.limit_ut.validity.valid;
  if(clipping.disabled)clipping.checked=false;
  for(const key of driftKeys){
   const inactive=key!==driftKeys[relative?0:1];
   vectors[key][0].closest('fieldset').hidden=inactive;
   for(const el of vectors[key])el.disabled=inactive;
  }
 }
 controls.moment_am2.oninput=sync;
 controls.limit_ut.oninput=sync;
 controls.conversion_hz.oninput=sync;
 sync();
 function read(){
  const data={};
  if(clipping.checked&&!clipping.disabled)data.clipping=true;
  for(const [key,el] of Object.entries(controls)){
   if(!el.disabled&&el.value!=='')data[key]=el.valueAsNumber;
  }
  for(const [key,inputs] of Object.entries(vectors)){
   if(inputs[0].disabled)continue;
   const values=inputs.map(el=>el.valueAsNumber);
   if(!driftKeys.includes(key)||values.some(v=>v!==0))data[key]=values;
  }
  if(releaseKeys.every(k=>data[k]===0))for(const key of releaseKeys)delete data[key];
  if(data.conversion_hz===0)delete data.conversion_hz;
  if(data.jitter_us===0)delete data.jitter_us;
  if(data.hand_peak_mm===0){
   delete data.hand_peak_mm;delete data.hand_duration_s;delete data.hand_lead_s;
  }
  if(data.lateral_x_mm===0&&data.lateral_y_mm===0){
   delete data.lateral_x_mm;delete data.lateral_y_mm;delete data.lateral_hz;
  }
  if(data.orientation_peak_deg){
   data.orientation_axis=orientationAxis.value;
  }else{
   delete data.orientation_peak_deg;delete data.orientation_hz;
  }
  return data;
 }
 function restore(values={},version,fs){
  const withRelease=version==='M8.6B-release-1';
  const bounds=releaseKeys.map(k=>values[k]);
  if(withRelease?(!bounds.every(v=>Number.isFinite(v)&&v>=0&&v<=2000&&Math.round(v*1000)/1000===v)||
     !bounds.some(v=>v>0)):bounds.some(v=>v!==undefined))throw Error('Check the saved release timing bounds.');
  const {conversion_hz:rateHz,conversion_loss_pct:loss}=values;
  const withConversions=version==='M8.6B-conversions-1'||(withRelease&&(rateHz!==undefined||loss!==undefined));
  if(withConversions?(!Number.isInteger(rateHz)||rateHz<1||rateHz>200||!Number.isFinite(loss)||loss<0||loss>100):
     rateHz!==undefined||loss!==undefined)throw Error('Check the saved conversion rate and loss probability.');
  const bound=values.jitter_us;
  const withJitter=version==='M8.6B-jitter-1'||((withRelease||withConversions)&&bound!==undefined);
  if(withJitter?(!Number.isInteger(bound)||bound<=0||!Number.isInteger(fs)||fs<25||fs>200||2*bound*fs>=1e6):
     bound!==undefined)throw Error('Check the saved timing jitter and sample rate.');
  const {hand_peak_mm:shift,hand_duration_s:duration,hand_lead_s:lead}=values;
  const withTiming=withJitter||withConversions||withRelease;
  const withHand=version==='M8.6B-hand-1'||(withTiming&&[shift,duration,lead].some(v=>v!==undefined));
  if(withHand?(![shift,duration,lead,fs].every(Number.isFinite)||!shift||Math.abs(shift)>45||
     fs<=0||duration<4/fs||lead<0||duration+lead>2):
     [shift,duration,lead].some(v=>v!==undefined))throw Error('Check the saved hand movement peak and timing.');
  const {orientation_axis:axis,orientation_peak_deg:peak,orientation_hz:hz}=values;
  const withOrientation=version==='M8.6B-orientation-1'||((withHand||withTiming)&&[axis,peak,hz].some(v=>v!==undefined));
  if(withOrientation?(!['X','Y','Z'].includes(axis)||!Number.isFinite(peak)||!peak||Math.abs(peak)>180||
     !Number.isFinite(hz)||hz<=0||hz>=100||!Number.isFinite(fs)||hz>=fs/2):
     [axis,peak,hz].some(v=>v!==undefined))throw Error('Check the saved magnet rotation axis, peak and frequency.');
  const {lateral_x_mm:x,lateral_y_mm:y,lateral_hz:f}=values;
  const withLateral=version==='M8.6B-lateral-1'||((withOrientation||withHand||withTiming)&&[x,y,f].some(v=>v!==undefined));
  const withDisturbance=withLateral||withOrientation||withHand||withTiming;
  const withClip=version==='M8.6B-clipping-1'||(withDisturbance&&values.clipping===true);
  const withDrift=version==='M8.6B-drift-1'||((withClip||withDisturbance)&&
   driftKeys.some(key=>values[key]!==undefined));
  if(withLateral?(![x,y,f].every(Number.isFinite)||(!x&&!y)||Math.max(Math.abs(x),Math.abs(y))>300||f<=0||f>=100):
     [x,y,f].some(v=>v!==undefined))throw Error('Check the saved lateral peaks and frequency.');
  if((values.clipping!==undefined&&typeof values.clipping!=='boolean')||Boolean(values.clipping)!==withClip||
     (withClip&&![controls.moment_am2,controls.limit_ut].every(el=>{
      const v=el===controls.moment_am2?values.moment_am2:values.limit_ut;
      return Number.isFinite(v)&&v>=Number(el.min)&&v<=Number(el.max);
     })))throw Error('Check the saved clipping setting, magnetic moment and axis limit.');
  const rate=driftKeys[values.moment_am2==null?0:1];
  for(const key of driftKeys){
   const v=values[key];
   if(v===undefined&&(!withDrift||key!==rate))continue;
   if(!Array.isArray(v)||v.length!==3||v.some(n=>!Number.isFinite(n)||Math.abs(n)>1e9)||
      (v.some(n=>n!==0)!==(withDrift&&key===rate)))throw Error('Check the saved XYZ drift rates and their units.');
  }
  for(const [key,el] of Object.entries(controls))el.value=values[key]??el.defaultValue;
  for(const [key,inputs] of Object.entries(vectors))inputs.forEach((el,i)=>el.value=values[key]?.[i]??0);
  orientationAxis.value=axis??'Y';
  clipping.checked=withClip;
  sync();
 }
 function render(m){
  const fmt=v=>v==null?'unavailable':Number(v.toPrecision(4)).toString();
  const review=m.inverse_status==='unsupported';
  const release=m.release,releaseStatus=byId('releaseStatus');
  releaseStatus.hidden=!release;
  releaseStatus.textContent='';
  if(release){
   const ms=s=>Math.round(s*1e6)/1000;
   const counts=s=>s.before+' before, '+s.ambiguous+' ambiguous, '+s.post_min+' at or after release';
   releaseStatus.textContent='Assumed release window · '+ms(release.earliest_s)+' to '+ms(release.latest_s)+
    ' ms around simulated zero. Usable signals only. Base · '+counts(release.base)+
    (release.comparison?'. Comparison · '+counts(release.comparison):'')+
    (release.pre_release?'. Hold · '+counts(release.pre_release):'')+
    (release.early_context_complete?'':'. No samples cover the early side of the window')+
    '. See release_ columns in CSV. Plots and any bank results use simulated zero.';
  }
  const conversions=m.conversions,coverage=byId('conversionStatus');
  coverage.hidden=!conversions;
  coverage.textContent='';
  if(conversions){
   const counts=s=>s.fresh+'/'+s.attempts+' fresh, '+s.valid+' usable, '+s.stale+' stale, '+
    s.unavailable+' unavailable, '+s.gaps+' in gaps'+(s.clipping?', '+s.clipping.at_limit+' at a limit':'');
   coverage.textContent='Synthetic conversions · '+conversions.rate_hz+' Hz · '+conversions.loss_pct+
    '% loss probability. Base · '+counts(conversions.base)+
    (conversions.comparison?'. Comparison · '+counts(conversions.comparison):'')+
    (conversions.pre_release?'. Hold · '+counts(conversions.pre_release):'')+
    '. Peak normalized XYZ change in the base case · '+fmt(conversions.base.peak_delta_normalized)+
    ' across '+conversions.base.paired_samples+' valid pairs. See conversion_ columns in CSV. '+
    'Plots and other summaries show the reference before conversion losses.';
  }
  const jitter=m.jitter,timing=byId('jitterStatus');
  timing.hidden=!jitter;
  timing.textContent='';
  if(jitter){
   const clock=s=>s.min_interval_us+'–'+s.max_interval_us+' µs between reads, '+
    s.over_15ms+' intervals over 15 ms';
   const effect=s=>s.valid_samples+'/'+s.samples+' valid, peak normalized XYZ change '+
    fmt(s.peak_delta_normalized)+' across '+s.paired_samples+' valid pairs';
   timing.textContent='Synthetic timing jitter · ±'+jitter.bound_us+' µs · seed '+jitter.seed+
    '. Free motion · '+clock(jitter.base)+'. Base · '+effect(jitter.base)+
    (jitter.comparison?'. Comparison · '+effect(jitter.comparison):'')+
    (jitter.pre_release?'. Hold · '+clock(jitter.pre_release)+', '+effect(jitter.pre_release):'')+
    '. The 15 ms check flags long intervals only. See jitter_ columns in CSV. Plots use nominal times.'+
    (conversions?'':' Bank comparisons use nominal times.');
  }
  const hand=m.hand,handStatus=byId('handStatus');
  handStatus.hidden=!hand;
  handStatus.textContent='';
  if(hand){
   handStatus.textContent='Synthetic hand movement · '+fmt(hand.peak_mm)+' mm from the hold, '+
    fmt(hand.start_s)+' to '+fmt(hand.return_s)+' s. '+hand.valid_samples+'/'+hand.samples+
    ' valid · peak normalized XYZ change '+fmt(hand.peak_delta_normalized)+' across '+
    hand.paired_moving_samples+' valid moving pairs against a steady hold.'+
    (hand.clipping?' '+hand.clipping.at_limit+' at or beyond the limit, '+hand.clipping.missing+' missing.':'')+
    ' See pre_release rows in CSV. Plots, field checks and bank comparisons exclude this hold.';
  }
  const motion=m.lateral,lateralStatus=byId('lateralStatus');
  lateralStatus.hidden=!motion;
  lateralStatus.textContent='';
  const describe=s=>s.valid_samples+'/'+s.samples+' valid, closest sample '+fmt(s.closest_sample_mm)+
   ' mm, peak normalized XYZ change '+fmt(s.peak_delta_normalized)+' across '+s.paired_samples+' valid pairs'+
   (s.clipping?', '+s.clipping.at_limit+' at or beyond the limit':'');
  if(motion){
   lateralStatus.textContent='Synthetic lateral motion · '+fmt(motion.peak_mm)+' mm at '+fmt(motion.frequency_hz)+
    ' Hz · vessel margin '+fmt(motion.vessel_margin_mm)+' mm. Base · '+describe(motion.base)+
    (motion.comparison?'. Comparison · '+describe(motion.comparison):'')+
    '. See lateral_ columns in CSV. Plots and the field check show the axial reference.';
  }
  const turn=m.orientation,rotationStatus=byId('orientationStatus');
  rotationStatus.hidden=!turn;
  rotationStatus.textContent='';
  if(turn){
   rotationStatus.textContent='Synthetic magnet rotation · '+fmt(turn.peak_deg)+'° about world +'+turn.axis+
    ' at '+fmt(turn.frequency_hz)+' Hz. Compared with fixed orientation on the '+turn.reference_path+
    ' path. Base · '+describe(turn.base)+(turn.comparison?'. Comparison · '+describe(turn.comparison):'')+
    '. See orientation_ columns in CSV. Plots show the axial reference.';
  }
  const d=m.drift,summary=byId('driftStatus');
  summary.hidden=!d;
  summary.textContent='';
  if(d){
   const counts=d.base_outside_range==null?'Range unchecked':
    'Drifted samples at or beyond the limit · base '+d.base_outside_range+
    (d.comparison_outside_range==null?'':' · comparison '+d.comparison_outside_range);
   summary.textContent='Synthetic drift on sensor X, Y, Z after '+fmt(d.elapsed_s)+' s · '+
    d.end_xyz.map(fmt).join(', ')+' '+d.units+'. '+counts+'. See Sensor drift in Plot.';
  }
  const clip=m.clipping,clipStatus=byId('clipStatus');
  clipStatus.hidden=!clip;
  clipStatus.textContent='';
  if(clip){
   const counts=s=>s.at_limit+' at or beyond the limit, '+s.beyond_limit+' beyond, '+s.missing+' missing';
   clipStatus.textContent='Synthetic clipping at ±'+fmt(clip.limit_ut)+' µT · base samples · '+counts(clip.base)+
    (clip.comparison?' · comparison · '+counts(clip.comparison):'')+'. See Clipped sensor XYZ in Plot.';
  }
  byId('fieldCheck').hidden=false;
  byId('fieldCheck').classList.toggle('review',Boolean(review||d?.base_outside_range||d?.comparison_outside_range||
   clip?.base.at_limit||clip?.comparison?.at_limit));
  const projection=m.best_projection==='release'?'the release projection':'sensor '+m.best_projection;
  byId('fieldStatus').textContent=review?'Position estimate unsupported. '+m.reason:
    'In this model, '+projection+' separates positions '+fmt(m.separation_mm)+' mm apart over the signed stroke.';
  const range={within:'Within selected range',unchecked:'Range unchecked',exceeded:'Range exceeded',uncertain:'Range uncertain'};
  byId('fieldRange').textContent='Closest approach '+fmt(m.closest_mm)+' mm · '+range[m.range_state]+
   (m.error_bound==null?'':' · Error bound '+fmt(m.error_bound)+' '+m.units)+
   (m.units==='µT'?' · Release contrast '+fmt(m.release_contrast_ut)+' µT':' · Relative signal only');
  const box=byId('fieldAxes');box.replaceChildren();
  for(const [key,p] of Object.entries(m.projections)){
   const line=document.createElement('p');
   line.textContent=(key==='release'?'Release projection':key)+' · '+p.trend+
    (p.stationary_mm.length?' at '+p.stationary_mm.map(fmt).join(', ')+' mm':'')+
    (p.minimum_slope==null?'':' · |slope| '+fmt(p.minimum_slope)+' to '+fmt(p.maximum_slope)+' '+m.units+'/mm')+
    (p.bounds?' · '+p.bounds.map(fmt).join(' to ')+' µT':'');
   box.append(line);
  }
  const metric=byId('metric');
  metric.querySelector('[value=clipped]').disabled=!clip;
  if(metric.value==='clipped'&&!clip)metric.value='field';
  metric.querySelector('[value=drift]').disabled=!d;
  if(metric.value==='drift'&&!d)metric.value='field';
  if(d){
   byId('fieldStatus').prepend('Nominal field only. ');
   byId('fieldRange').prepend('Before drift · ');
  }
  if(motion||turn){
   byId('fieldRange').prepend('Axial reference · ');
   if(d)summary.prepend('Axial reference · ');
   if(clip)clipStatus.prepend('Axial reference · ');
  }
  if(hand){
   byId('fieldRange').prepend('After release · ');
   byId('fieldStatus').prepend('After release · ');
  }
  if(conversions)byId('fieldStatus').prepend('Before conversion losses · ');
  metric.querySelector('[value=absolute]').disabled=m.units!=='µT';
  if(metric.value==='absolute'&&m.units!=='µT')metric.value='stroke';
 }
 return {read,restore,render};
}
