// Main laboratory navigation. Measurement commands remain on Studio's single device owner.
const h=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const fmt=(x,u='')=>Number.isFinite(x)?Number(x.toPrecision(5)).toLocaleString('en-US',{maximumSignificantDigits:5})+(u?' '+u:''):'—'
const tag=t=>`<span class="lab-tag">${h(t)}</span>`
const jump=(page,label,main=false)=>`<button type="button" class="btn ${main?'btn-primary':'btn-outline'}" data-page="${page}">${h(label)}</button>`
const action=(key,label,id='',main=false)=>`<button type="button" class="btn ${main?'btn-primary':'btn-outline'}" data-lab="${key}" data-id="${h(id)}">${h(label)}</button>`
const exportZip=id=>`<a class="btn btn-outline" href="/api/experiments/${encodeURIComponent(id)}/export" download>Export ZIP ↓</a>`
const header=(label,title,text)=>`<header class="lab-head"><div class="lab-kicker">${label}</div><h1>${title}</h1><p>${text}</p></header>`
const card=(title,body)=>`<section class="lab-card"><h2>${title}</h2>${body}</section>`
const details=(title,body)=>`<details class="lab-fold"><summary>${h(title)}</summary>${body}</details>`
const metric=(label,v)=>`<div><span>${h(label)}</span><strong>${v}</strong></div>`
const icons=[
 '<path d="M16 5h16M20 5v14L8 37q-3 6 4 6h24q7 0 4-6L28 19V5M16 27q6-3 11 0t6 0M20 35h2m6-3h1"/>',
 '<path d="M24 4C21 11 9 23 9 30a15 15 0 0 0 30 0C39 23 27 11 24 4ZM15 31q1 6 8 7"/>',
 '<path d="M3 24q5-40 11 0t11 0 10 0 10 0M4 24h40" />',
 '<path d="M7 6v35h35M14 33V23m10 10V18m10 15V13M13 16l10-6 8 1 9-6"/>'
]
const modes=[
 ['calibrate','Calibration','Record a known fluid and save its independent viscosity.'],
 ['sample','Test fluid','Measure damping and compare dynamic and kinematic viscosity.'],
 ['simulation','Simulation','Explore virtual fluids, spring motion and the 3D twin.'],
 ['records','Analysis & library','Find named trials, compare results and download recordings.']
]
function home(S){
 const last=S.experiments.find(e=>e.metadata?.studio)
 return `<div class="lab-shell">${header('VibraSense Studio','What would you like to do?','Choose a workspace. Your recordings stay on this computer.')}
 <div class="lab-tiles">${modes.map(([id,title,text],i)=>`<button data-page="${id}" class="lab-tile tile-${i}">
 <svg aria-hidden="true" viewBox="0 0 48 48">${icons[i]}</svg><span>${title}</span><small>${text}</small><b aria-hidden="true">↗</b></button>`).join('')}</div>
 <div class="lab-foot">${last?`<div><small>Most recent session</small><b>${h(last.label)}</b></div>${action('open','Open session',last.id)}`:`<div><b>First measurement?</b><small>Check the probe, set equilibrium and confirm the stretch.</small></div>${jump('handbook','Open guide')}`}</div></div>`
}
const steps=i=>`<ol class="lab-steps">${['Sample','Equilibrium','Initial stretch','Release','Results'].map((v,n)=>`<li class="${n===i?'here':n<i?'done':''}" ${n===i?'aria-current="step"':''}><b>${n+1}</b>${v}</li>`).join('')}</ol>`
const setupField=(label,key,attrs='')=>`<label>${label}<input required name="${key}" ${attrs}></label>`
function setup(S){
 const known=S.page==='calibrate'
 const fluids=['Water','Sunflower cooking oil','CPC Superex 1000 SAE 50','Glycerin','Custom']
 return `<div class="lab-shell">${header('Direct damping · 30 mm',known?'Calibrate a fluid':'Test a fluid',known?'Record the fluid first. Add the independent viscosity after recording to avoid bias.':'Use a sample code. Only motion, density and sensor measurements enter the analysis.')}
 ${steps(0)}
 <form id="lab-start" data-mode="${S.page}" class="lab-layout">
 <section class="lab-card"><h2>Sample details</h2><div class="lab-fields">
 ${setupField(known?'Calibration name / batch':'Sample name / code','name','maxlength="90" placeholder="e.g. Batch 24"')}
 ${known?`<label>Reference fluid<select name="profile">${fluids.map(f=>`<option>${f}</option>`).join('')}</select></label>`:''}
 <label>Releases<select name="releases">${Array.from({length:11},(_,i)=>`<option ${i===1?'selected':''} value="${i+2}">${i+2}${i===1?' · recommended':''}</option>`).join('')}</select></label>
 ${setupField('Density (kg/m³)','density','type="number" min="770" max="1280" step="any" placeholder="Measured value"')}
 ${setupField('Density uncertainty (± kg/m³)','uncertainty','type="number" min=".001" step="any"')}
 <label>Apparatus<select required name="apparatus">${S.apparatus.map(a=>`<option value="${h(a.id)}" ${a.id==='measured-60g'?'selected':''}>${h(a.name)}</option>`).join('')}</select></label>
 </div><p class="lab-note">Use the density measured at the probe temperature. Three releases are recommended for a slow return.</p>
 <label class="lab-check"><input type="checkbox" required name="setup_checked">I checked immersion, bottom sensor, clearance and 30 mm travel.</label>
 <p class="lab-match">Studio checks the recorded motion against compatible real calibrations, then compares the result with virtual models.</p></section>
 <aside>${card('Sensor temperature',`<div class="lab-temp" data-probe>Waiting</div><p data-probe-note></p><div class="lab-buttons"><button type="button" class="btn btn-outline" data-act="open-connect">Manage device</button></div>`)}
 ${card('Ready to record?',`<p>Next, let the ball hang freely and set equilibrium. You’ll confirm the 30 mm mark after that.</p><button class="btn btn-primary" id="lab-save" disabled>Save setup &amp; continue →</button><p role="alert" class="lab-alert"></p>`)}</aside>
 </form></div>`
}
function prepare(S,e,sum){
 const a=e.metadata.exhibition
 return `<div class="lab-shell">${header('Direct damping · Attempt '+(sum.trials.length+1),h(e.label),'Set a fresh equilibrium for each release. Studio records continuously from rest through the end of the motion.')}
 ${steps(1)}
 <div class="lab-layout">${card('Set equilibrium',`<p>Let the ball hang freely in the liquid, clear of the walls and bottom. Keep your hands off it until the screen says to pull down.</p>
 <div class="lab-buttons"><button class="btn btn-primary" data-act="guided-start" id="lab-record">Set equilibrium</button>${action('open','Session details',e.id)}</div>
 <p role="alert" class="lab-alert">${h(S.holdError)}</p>
 <label class="lab-check"><input type="checkbox" id="guide-sound">Sound cues · one beep to pull, two to release</label><p id="sound-status" role="status"></p>
 <p class="lab-note">Next you’ll set the initial stretch at 30 mm, then record the release.</p>`)}
 <aside>${card('Equilibrium · 0 mm',`<canvas class="guide-art" data-phase="rest" data-stroke="30" data-mount="bottom" width="688" height="510" aria-label="Ball hanging at rest"></canvas><div class="lab-temp" data-probe></div><p data-probe-note></p><p>${a.group_size} eligible releases planned · ${a.max_attempts} attempts maximum</p>`)}</aside></div></div>`
}
function recording(e,preview){
 return `<div class="lab-shell" id="lab-guided">${header('Continuous recording',h(e.label),'Follow the computer cues. Keep the ESP32 connected until the recording is saved.')}
 <div id="capture-steps">${steps(1)}</div><div class="lab-layout">
 <section class="lab-card"><h2 id="stage-title">Measuring equilibrium</h2>
 <p id="capture-state" class="lab-note" aria-live="assertive" role="status"></p>
 <div id="stroke-controls" hidden>
 <p>Pull the ball <b>down 30 mm from equilibrium</b>. Hold it at the ruler mark, then confirm the distance below.</p>
 <label>Measured stretch (mm)<input id="motion-mm" required type="number" min="29.5" max="30.5" step="any" value="30"></label>
 <label class="lab-check"><input type="checkbox" id="auto-release">Give the release cue automatically once the stretch is saved</label>
 <button class="btn btn-primary" data-act="guided-stretch" disabled>Set initial stretch</button></div>
 <div id="release-controls" hidden><p>Keep holding at the mark. Press the button, then wait for the green cue before letting go.</p>
 <button class="btn btn-primary" data-act="guided-release" disabled>Record release</button></div>
 <div id="capture-time" class="small"></div>
 <div class="progress-track" id="stage-progress"><span id="capture-progress-fill"></span></div>
 <div class="lab-buttons"><button class="btn btn-outline" data-act="cancel-capture">Stop and keep data</button></div>
 </section>
 <aside>${card('Live recording',`<p id="recorded-rest"></p><p id="recorded-stretch"></p>${preview}`)}</aside>
 </div></div>`
}
function updateRecording(st,age){
 const root=document.querySelector('#lab-guided')
 const g=st.raw?.steps
 if(!root||!g)return
 const get=id=>root.querySelector('#'+id)
 const stage=st.phase==='saving'||st.raw.state!=='LIVE'?'saving':g.stage
 if(root.dataset.stage!==stage){
  root.dataset.stage=stage
  get('capture-steps').innerHTML=steps(stage==='equilibrium'?1:['stretch','checking'].includes(stage)?2:3)
  get('stage-title').textContent=({equilibrium:'Measuring equilibrium',stretch:'Set initial stretch',checking:'Checking initial stretch',ready:'Record the release',arming:'Keep holding',cue:'Release',decay:'Recording the return',saving:'Saving your recording'})[stage]
  get('stroke-controls').hidden=stage!=='stretch'
  get('release-controls').hidden=stage!=='ready'
  get('stage-progress').hidden=!['equilibrium','decay'].includes(stage)
 }
 const current=age<1.2&&g.fresh&&!st.connection_message&&st.raw.saved===st.raw.produced&&st.phase==='raw_recording'
 root.classList.toggle('give-cue',stage==='cue'&&current)
 for(const b of root.querySelectorAll('[data-act^="guided-"]'))b.disabled=!current||!!b.dataset.pending
 get('capture-time').textContent=['equilibrium','stretch','checking','ready','arming'].includes(stage)?g.remaining_s+' s left for this step':''
 const counts=v=>v.map(n=>fmt(n)).join(' / ')+' XYZ counts'
 get('recorded-rest').textContent=g.equilibrium.length?'Equilibrium saved · '+counts(g.equilibrium):'Waiting for a settled reference…'
 get('recorded-stretch').textContent=g.stretch.length?'Initial stretch saved · '+fmt(g.measured_mm,'mm')+' · '+counts(g.stretch):''
}
function models(p,rows){
 if(!rows?.length)return ''
 const ranked=rows[0].rank!=null
 const first=rows[0]
 const hi=Math.max(...rows.map(v=>Math.log1p(v.cp)))
 return card(ranked?'Models closest to the calibration':'Model comparison',`
 ${ranked?`<p class="lab-note"><b>Closest · ${h(first.name)}</b> · ${fmt(first.cp,'cP')} · ${fmt(first.cst,'cSt')} · ${fmt(first.difference_pct,'%')} difference</p>
 <p>Smallest absolute percentage difference in dynamic viscosity first. Agreement with this reference does not prove accuracy or identify the liquid.</p>`:'<p>No compatible real reference. The available models are unranked.</p>'}
 <p>Model cSt values use your sample density of ${fmt(p.density_kg_m3,'kg/m³')}. Bars show relative viscosity on a log scale.</p>
 <div class="lab-table"><table><thead><tr><th>Method</th><th>Dynamic · cP</th><th>Kinematic · cSt</th>${ranked?'<th>Difference</th>':''}</tr></thead><tbody>${rows.map(r=>`<tr><td><b>${ranked?r.rank+'. ':''}${h(r.name)}</b><small>${h(r.kind)}</small><i style="width:${100*Math.log1p(r.cp)/hi}%"></i></td><td>${fmt(r.cp)}</td><td>${fmt(r.cst)}</td>${ranked?`<td>${fmt(r.difference_pct,'%')}</td>`:''}</tr>`).join('')}</tbody></table></div>`)
}
export function directResult(p,replay=false,ranking=p?.ranking){
 const d=p?.direct
 if(!d)return ''
 const a=d.nearest,q=d.estimate,l=d.axial
 const pts=d.points||[]
 return `<div class="lab-shell lab-report"><section class="lab-hero">
 <div class="lab-kicker">${p.original_lock?'Reanalysis · ':replay?'Historical replay · ':''}${a?'Nearest real calibration · reference value':'Real calibration'}</div>
 <h2>${a?h(a.name):'No compatible calibration'}</h2>
 ${a?`<div class="lab-metrics">${metric('Reference dynamic',fmt(a.cp,'cP'))}${metric('Reference kinematic',fmt(a.cst,'cSt'))}${metric('Reference temperature',fmt(a.temperature_c,'°C'))}</div>
 <p>Calibration density ${fmt(a.density_kg_m3,'kg/m³')}. ${h(a.note)}</p>
 <p>Sample · ${fmt(p.temperature_c,'°C')} · ${fmt(p.density_kg_m3,'kg/m³')}. At this density the same ${fmt(a.cp,'cP')} corresponds to ${fmt(a.equivalent_cSt,'cSt')}.</p>
 <p>This is the nearest recorded reference. Your sample’s viscosity and identity remain unverified.</p>`:`<p>${h(d.reason)}</p>`}
 </section>
 ${models(p,ranking)}
 ${q?card(l?'Water-like response · preliminary':'Direct interpolation · preliminary',`<div class="lab-pair">${metric('Model dynamic',fmt(q.cp,'cP'))}${metric('Model kinematic',fmt(q.cst,'cSt'))}</div><p>${h(d.reason)}</p>`):a?`<p class="lab-note">${h(d.reason)}</p>`:''}
 ${l?card('Repeatability across '+l.releases.length+' releases',`
 ${l.warnings.map(w=>`<p class="lab-note"><b>Check setup</b> · ${h(w)}</p>`).join('')}
 <div class="lab-metrics">${metric('Release range',l.release_range.map(x=>fmt(x)).join(' – ')+' cP')}${metric('Fit window range',l.window_range.map(x=>fmt(x)).join(' – ')+' cP')}${metric('Axial frequency',l.frequency_range_hz.map(x=>fmt(x)).join(' – ')+' Hz')}</div>
 <p>These ranges describe variation in these recordings. Physical accuracy remains unverified. The pure water reference at ${fmt(p.temperature_c,'°C')} is ${fmt(l.pure_water_reference_cp,'cP')} at 0.1 MPa. It is a separate check. The difference is ${fmt(100*(l.cp/l.pure_water_reference_cp-1),'%')} if this is pure water.</p>
 ${details('Inspect each release',l.releases.map((r,i)=>`<p><b>Release ${i+1} · ${fmt(r.cp,'cP')} · ${fmt(r.cst,'cSt')}</b><br>${r.windows.map(w=>`${w.offset_s}–${w.offset_s+12} s · β ${fmt(w.beta,'s⁻¹')} · ${fmt(w.hz,'Hz')} · R² ${fmt(w.r2)}`).join('<br>')}</p>`).join(''))}
 <p>The estimate uses late motion along the stretch axis, compared with water controls C2 and C5. A separate historical water check read 0.831 cP against 1.018 cP. Check a known sample after a change in mounting or immersion.</p>`):''}
 ${card('Virtual prediction · Study 38',`<div class="lab-pair">${metric('Model dynamic',fmt(p.research_cP,'cP'))}${metric('Model kinematic',fmt(p.research_cSt,'cSt'))}</div>
 <p>Simulation-trained model · density ${fmt(p.density_kg_m3,'kg/m³')} · ${p.low_cP?'simulation band '+fmt(p.low_cP)+' – '+fmt(p.high_cP,'cP'):h(p.reason)}. Physical accuracy is unverified.</p>
 ${p.model_guidance&&!p.model_guidance.startsWith("Use the real curve")?`<p class="lab-note">${h(p.model_guidance)}</p>`:''}
 ${(p.virtual_banks||[]).map(v=>`<p><b>${h(v.bank)} waveform match</b> · ${fmt(v.cp,'cP')} · ${fmt(1000*v.cp/p.density_kg_m3,'cSt')}${v.edge?' · edge of simulated range':''}</p>`).join('')}`)}
 ${d.loss_s?card('Damping · oscillatory fit',`<div class="lab-metrics">${metric('Loss time τ',fmt(d.loss_s,'s'))}${metric('Decay β',fmt(d.beta_per_s,'s⁻¹'))}${metric('Ratio ζ',fmt(d.ratio))}${metric('Natural frequency',fmt(d.natural_hz,'Hz'))}</div>
 ${pts.length?`<h3>Distance from recorded responses</h3><p>Shorter bars mean closer motion after density adjustment. The comparison window is ±2 °C.</p>
 ${pts.slice().sort((u,v)=>u.distance-v.distance).map(v=>`<div class="lab-point"><span>${h(v.name)} · ${fmt(v.cp,'cP')}</span><b>${v.eligible?fmt(v.distance):'Temperature mismatch'}</b><i style="width:${100*v.distance/Math.max(...pts.map(r=>r.distance),.01)}%"></i></div>`).join('')}`:''}`):''}

 ${p.groups?card('Release groups',p.groups.map(g=>`<p><b>Releases ${g.release_numbers.join(', ')}</b> · ${fmt(g.research_cP,'cP')} · ${fmt(g.research_cSt,'cSt')}<br>${g.low_cP?'Simulation band '+fmt(g.low_cP)+' to '+fmt(g.high_cP,'cP'):h(g.reason)}</p>`).join('')):''}</div>`
}

function chart(rows){
 const colors=['#037f79','#c46b20','#4566bb','#9a4092']
 let sets=rows.map((a,i)=>({label:a.label,color:colors[i],points:a.chart?.fit?.filter(p=>[p[0],p[2],p[3]].every(Number.isFinite)).map(p=>[p[0],p[2]-p[3]])||[]}))
 if(!sets.some(s=>s.points.length))return '<p>No signed fit is available. Use the trial CSV to inspect raw data.</p>'
 const curves=sets.map(s=>{
   const max=Math.max(...s.points.map(p=>Math.abs(p[1])),1e-9)
   return `<path stroke="${s.color}" fill="none" stroke-width="2" d="${s.points.filter(p=>p[0]>=0&&p[0]<=15).map(([t,y],i)=>(i?'L':'M')+(40+t*48).toFixed(2)+' '+(121-95*y/max).toFixed(2)).join(' ')}"/>`
 }).join('')
 return `<svg class="lab-overlay" viewBox="0 0 790 252" role="img" aria-label="Signed response after release, normalized per trial">${[0,3,6,9,12,15].map(t=>`<path stroke="#d3e5e3" d="M${40+48*t} 18v204"/><text x="${40+48*t}" y="242" text-anchor="middle">${t} s</text>`).join('')}<path stroke="#9eb9b8" d="M40 121h720"/><text x="6" y="32">+1</text><text x="6" y="216">−1</text>${curves}</svg>
 <div class="lab-buttons">${sets.map(s=>`<b style="color:${s.color}">● ${h(s.label)}${s.points.length?'':' · unavailable'}</b>`).join('')}</div><p>Fitted motion about the rest baseline, timed from release. Each trace is scaled by its own peak amplitude. Gaps in evidence are never treated as a fit.</p>`
}
export function trialDetails(o){
 return o.attempts.map((t,i)=>{
  const r=o.reviews[i],d=t.damping||{}
  const title=r?.confirmation?.trial_name||o.experiment.label+' · '+String(i+1).padStart(2,'0')
  const virtual=(t.virtual||[]).map(v=>`<p>${h(v.bank)} · ${fmt(v.nearest_cP,'cP')} · normalized RMS ${fmt(v.rms)} ${h(v.note)}</p>`).join('')
  return details(title+' · '+(d.label||d.regime||'Unresolved')+' · '+(r?r.reasons.length?'Excluded':'Eligible':'Pending'),`
   <p>${h(r?.reasons?.join(' ')||d.reason||t.reason)}</p><div class="lab-metrics">${metric('Decay β',fmt(d.beta_per_s,'s⁻¹'))}${metric('Ratio ζ',fmt(d.ratio))}${metric('Damped frequency',fmt(d.damped_hz,'Hz'))}${metric('Temperature',fmt(t.temperature_c,'°C'))}</div>
    ${d.relaxation_s!=null?`<p>Return time ${fmt(d.relaxation_s,'s')} · Slow rate ${fmt(d.slow_per_s,'s⁻¹')} · Fast rate ${fmt(d.fast_per_s,'s⁻¹')}</p>`:''}
   <p>${h(d.action)} ${h((d.warnings||[]).join(' · '))}</p>
   ${r?`<p>Equilibrium XYZ ${h(r.rest?.slice(0,3).join(', ')||'—')} · Hold XYZ ${h(r.hold?.slice(0,3).join(', ')||'—')} counts</p>`:''}
   <a href="/api/trials/${encodeURIComponent(t.id)}/raw" class="btn btn-outline" download>Download raw CSV</a>
   ${virtual?'<h3>Virtual waveform comparisons</h3>'+virtual:''}${details('Full release record','<pre>'+h(JSON.stringify({trial:t,review:r},null,2))+'</pre>')}`)
 }).join('')
}
function guidance(){
 return `<div class="lab-shell">${header('Help & equations','From release to viscosity','Only an independently checked standard can establish accuracy.')}
 ${card('Run an experiment',`<ol class="lab-how"><li><b>Connect and choose a mode</b>Use Manage device and confirm the correct ESP32 port. Recover any pending recording first. Choose Calibration for an independent standard or Test fluid for a blind sample.</li>
 <li><b>Prepare the sample</b>Measure density and uncertainty at the indicated temperature. Select your apparatus. Studio reads the probe automatically. Each release must stay within 0.5 °C of the setup temperature. This checks consistency. The probe accuracy remains unverified. The measured 60 g setup enables the three built-in references after the sensor and motion checks. Changing the physical setup without updating its saved geometry cannot be detected from motion alone. Three releases are recommended.</li>
 <li><b>Start at equilibrium</b>Keep the ball immersed and clear of the walls. Press Set equilibrium. Wait until equilibrium is saved before pulling down.</li>
 <li><b>Hold and release</b>Pull down to the measured 30 mm mark and press Set initial stretch. Keep holding. Press Record release or choose the automatic cue before confirming the stretch. Let go without pushing only on “Release now”. The PC checks the actual onset and continues through the decay. Wait for the save. Give each release a name. Exclude contact or an assisted release.</li>
 <li><b>Review and save</b>Use Analysis &amp; library to resume, inspect attempts and compare up to four releases. Export ZIP includes original recordings, models and review history. Enter a separate reference after the result locks. Only eligible certified controls can influence later comparisons.</li></ol>`)}
 ${card('How the models work',`<p><b>Direct damping.</b> A signed projection of the three magnetic axes is fitted after release. Counts are not a calibrated displacement. Raw magnetic decay and the fitted loss time are different quantities.</p>
 <p class="lab-equation">m x″ + c x′ + k x = 0<br>ωₙ = √(k/m) &nbsp; β = c/(2m) &nbsp; ζ = β/ωₙ</p>
 <p>m is effective mass, c is linear drag and k is stiffness. The ideal underdamped envelope is proportional to exp(−βt). ζ below one is underdamped, one is critical, above one is overdamped. Slow motion alone cannot prove overdamping. The classifier compares competing fits and can withhold a ratio.</p>
 <p class="lab-equation">τ = 2β/ωₙ² &nbsp; · &nbsp; ν [cSt] = 1000 μ [cP] / ρ [kg/m³]</p>
 <p>Dynamic viscosity μ measures resistance to shear. Kinematic viscosity ν includes density ρ. One cP equals one mPa·s. One cSt equals one mm²/s.</p>
 <p><b>Water-like responses.</b> For a matching rig, temperature and near-water density, Studio checks the axial signal at 3–15, 5–17 and 7–19 s after release. Each window compares β minus dry decay with C2 and C5 using the same fit. The middle value represents each release. The median across releases is conditional on this local model. The separate pure water reference uses IAPWS SR6-08 at the measured temperature. No sample name enters the fit.</p>
 <p><b>Nearest real calibration.</b> The real reference is shown first with its recorded properties. Available models are ordered by 100 × |μmodel − μreference| / μreference. This measures agreement only. The comparison uses x = ln[(τ − τdry)/(1 s · ρ/1000)] with τdry ≈ 0.00017222 s. The smallest absolute difference in x wins. The direct curve interpolates log kinematic viscosity only between compatible points. It withholds values for reversed trends and outside the bracket. A nearest point is shown at most 0.4 log units beyond the response range. A ±2 °C screen is not a temperature correction.</p>
 <p><b>Learning and comparisons.</b> Water and both oil points are experimental response anchors. The oil properties are provisional. Compatible independently labelled controls add neighbors for future runs. The simulation-trained Study 38 ensemble combines waveform models and physics. Its interval describes simulated residuals. The local assistant selects checked numerical explanations, with automatic numerical fallback when offline or short of memory.</p>`)}
 ${card('If a result is missing',`<p>Check the probe, same-temperature density, independent equilibrium, 30 mm travel, fresh XYZ, clipping and a sufficiently long free decay. Never force a value from a damaged trace. A slow return needs three releases. Preserve journals and wait for the verified save, especially during heavy disk activity. Averages do not guarantee uninterrupted recording.</p>
 <div class="lab-buttons">${jump('sensor','Sensor checks')}${jump('advanced','Settings & diagnostics')}<a class="btn btn-outline" href="/web/release.html">Setup & firmware</a></div>`)}</div>`
}
function recordsPage(db){
 return `<div class="lab-shell">${header('Analysis & library','Results history','Search by session or trial name. Select up to four releases for a side-by-side comparison.')}
 <div class="lab-buttons">${action('replay','Replay recorded groups')}<a class="btn btn-outline" href="/web/bench.html?library=1">Saved calibration models</a>${jump('library','Sensor calibrations')}${jump('history','Full archives')}</div>
 ${card('Real calibration points',`<div class="lab-anchors">${db.anchors.map(a=>`<div><small>${h(a.source)} · ${fmt(a.temperature_c,'°C')}</small><b>${h(a.name)}</b><strong>${fmt(a.cp,'cP')} · ${fmt(a.cst,'cSt')}</strong><span>${h(a.note)}</span></div>`).join('')}</div>`)}
 ${card('Experiments and calibrations',`<div class="lab-filters"><input type="search" id="lab-search" placeholder="Find sample, trial or date" aria-label="Search history"><select id="lab-filter" aria-label="Filter history"><option value="all">All records</option><option value="ref">Calibrations</option><option value="query">Tests & controls</option></select></div>
 <div class="lab-buttons lab-compare">${action('compare','Compare selected','',true)}${action('download','Download comparison CSV')}${action('clear','Clear')}<span id="lab-count" role="status">0 selected</span></div>
 <div id="lab-comparison"></div><div id="lab-list"></div>`)}</div>`
}
const sampleLabel=r=>r.calibration?'Calibration':r.kind==='air'?'Air control':'Test'
function recordRow(r,selected){
 return `<article class="lab-record"><div class="lab-row"><div>${tag(sampleLabel(r))}<small>${h(r.created.slice(0,16).replace('T',' '))} · ${h(r.id.slice(0,8))}</small><h3>${h(r.label)}</h3><small>${h(r.method)} · ${fmt(r.temp,'°C')} · ${fmt(r.density,'kg/m³')} · ${r.trials.length} attempts</small></div>
 <div class="lab-buttons">${action(r.session?'open':'legacy',r.session&&!r.locked?'Resume':'View results',r.id,true)}${exportZip(r.id)}</div></div>
 <div class="lab-metrics">${r.reference?metric('Entered reference',fmt(r.reference,'cP')):''}${metric('Nearest reference',h(r.nearest?.name||'—')+' · '+fmt(r.nearest?.cp,'cP')+' · '+fmt(r.nearest?.cst,'cSt'))}${metric(r.local_review?'Original · open for reanalysis':r.method_id==='axial-water-1'?'Water-like estimate':'Direct curve',fmt(r.direct?.cp,'cP')+' · '+fmt(r.direct?.cst,'cSt'))}${metric('Study 38',fmt(r.model,'cP')+' · '+fmt(r.model?1000*r.model/r.density:null,'cSt'))}</div>
 ${r.trials.length?details('Trials and raw data ('+r.trials.length+')',r.trials.map(t=>`<div class="lab-row"><label class="lab-check"><input type="checkbox" data-trial-key="${h(t.id)}" ${selected.has(t.id)?'checked':''}><span>${h(t.name)}<small>${h(t.source)} · ${h(t.label||t.regime||'Unresolved')} · ${fmt(t.temperature,'°C')} · ${t.exclusions?t.exclusions.length?'Excluded':'Eligible':r.session?'Pending':t.accepted?'Accepted':'Diagnostic'}</small></span></label><a download href="/api/trials/${encodeURIComponent(t.id)}/raw">Raw CSV ↓</a></div>`).join('')):'<p>No releases recorded yet.</p>'}</article>`
}
const cols=['Session','Trial','Source','Temperature °C','Damping','β (1/s)','ζ','Hz','Group nearest cP','Reference cSt','Reference temperature °C','Group nearest at sample density cSt','Group direct cP','Group direct cSt','Group model cP','Group model cSt','Trial ID']
const values=({r,t})=>[r.label,t.name,t.source,t.temperature,t.label||t.regime,t.beta,t.ratio,t.hz,r.nearest?.cp,r.nearest?.cst,r.nearest?.temperature_c,r.nearest?.equivalent_cSt,r.direct?.cp,r.direct?.cst,r.model,r.model?1000*r.model/r.density:null,t.id]
function csv(rows){
 const quote=v=>{let s=String(v??'');if(typeof v==='string'&&/^\s*[=+@-]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"'}
 const blob=new Blob(['\ufeff'+[cols,...rows.map(values)].map(a=>a.map(quote).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'})
 const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='VibraSense-comparison.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),2500)
}

export function createLab({S,api,navigate,refreshData,toast,readings,exhibition}){
 let db=null,selected=new Map(),loaded=false,draft={},token=0
 const $=s=>document.querySelector(s)
 const fields=()=>$('#lab-start')
 function live(){
  const el=$('[data-probe]')
  if(!el)return
  const st=S.status, r=readings()
  const caps=st?.identity?.capabilities||[]
  const supported=['RAW1','EVID1','HOLD2','MOTION1'].every(k=>caps.includes(k))
  const usable=st?.connected&&!st.demo&&!st.status_failures&&st.connection_state==='connected'&&r.link==='connected'&&r.temp!=null&&r.temp>=0&&r.temp<=100
  const why=!usable?'Connect the physical ESP32 and wait for a fresh probe reading.':st.can_recover||['LIVE','STOPPED'].includes(st.raw?.state)?'Recover the pending recording first.':!supported?'Check the continuous hold firmware in Setup & firmware.':!r.ok||st.sensor_state!=='ready'?'Waiting for fresh XYZ.':''
  el.textContent=usable?fmt(r.temp,'°C'):'Waiting for probe'
  $('[data-probe-note]').textContent=why||'Live reading · saved automatically with your sample'
  const b=$('#lab-save')||$('#lab-record')
  if(b)b.disabled=!!why||loaded
 }
 function list(){
  const search=$('#lab-search').value.toLocaleLowerCase().trim()
  const filter=$('#lab-filter').value
  const rows=db.records.filter(r=>(filter==='all'||r.calibration===(filter==='ref'))&&[r.label,r.profile,r.id,r.created,...r.trials.map(t=>t.name)].join(' ').toLocaleLowerCase().includes(search))
  $('#lab-list').innerHTML=rows.map(r=>recordRow(r,selected)).join('')||'<p>No matching records. Start a calibration or a test to save a session.</p>'
 }
 function count(){
  token++
  $('#lab-count').textContent=selected.size+' selected'
  $('#lab-comparison').innerHTML=''
  for(const k of ['compare','download','clear'])$('button[data-lab="'+k+'"]').disabled=!selected.size
 }
 document.addEventListener('change',ev=>{
  const box=ev.target
  if(box.id==='lab-filter')list()
  if(!box.dataset.trialKey)return
  const id=box.dataset.trialKey
  if(box.checked){
   if(selected.size>=4){box.checked=false;return toast('Select up to four trials.','warn')}
   const r=db.records.find(r=>r.trials.some(t=>t.id===id))
   selected.set(id,{r,t:r.trials.find(t=>t.id===id)})
  }else selected.delete(id)
  count()
 })
 document.addEventListener('input',ev=>{
  if(ev.target.id==='lab-search')list()
  if(ev.target.closest('#lab-start'))draft[S.page]=Object.fromEntries(new FormData(fields()))
 })
 document.addEventListener('click',async ev=>{
  const b=ev.target.closest('[data-lab]')
  if(!b||S.status?.busy)return
  const {lab:k,id}=b.dataset
  try{
   if(k==='open')return await exhibition.open(id)
   if(k==='replay')return await exhibition.replay()
   if(k==='virtual')return await exhibition.simulate()
   if(k==='legacy'){S.experimentFocus=id;S.trialFocus=null;return navigate('history')}
   if(k==='clear'){selected.clear();list();count();return}
   const rows=Array.from(selected.values())
   if(k==='download')return csv(rows)
   if(k==='compare'){
    const target=$('#lab-comparison'),index=++token
    target.innerHTML='<p role="status">Reading saved traces…</p>'
    const traces=await Promise.all(rows.map(async({t})=>{
     const trace=await api('/exhibition/trace/'+encodeURIComponent(t.id)).catch(()=>({}))
     return {label:t.name,chart:trace.chart}
    }))
    if(index!==token||!target.isConnected)return
    target.innerHTML=`<h3>Release comparison</h3>${chart(traces)}
    <div class="lab-table"><table><tbody>${cols.map((c,i)=>`<tr><th>${h(c)}</th>${rows.map(v=>{const x=values(v)[i];return '<td>'+h(typeof x==='number'?fmt(x):x??'—')+'</td>'}).join('')}</tr>`).join('')}</tbody></table></div>
    <p>Group estimates describe a session. Excluded attempts do not contribute to those numbers.</p>`
    target.scrollIntoView({block:'nearest'})
   }
  }catch(e){toast(e.message,'error')}
 })
 document.addEventListener('submit',async ev=>{
  const f=ev.target
  if(f.id!=='lab-start')return
  ev.preventDefault()
  if(loaded)return
  const d=Object.fromEntries(new FormData(f))
  for(const field of ['density','uncertainty','releases'])d[field]=Number(d[field])
  d.setup_checked=!!d.setup_checked
  d.mode=f.dataset.mode
  loaded=true;live()
  try{
   const result=await api('/exhibition/direct','POST',d)
   delete draft[d.mode]
   await refreshData()
   if(f.isConnected){
    try{await exhibition.prepare(result.id)}
    catch(e){toast(e.message,'error');await exhibition.open(result.id)}
   }
   else toast('Setup saved in Analysis & library.')
  }catch(e){f.querySelector('.lab-alert').textContent=e.message}
  finally{loaded=false;live()}
 })
 return {
  async page(){
   if(S.page==='home')return home(S)
   if(S.page==='handbook')return guidance()
   if(S.page==='records'){
    selected.clear();db=await api('/exhibition/records')
    return recordsPage(db)
   }
   return setup(S)
  },
  section(p){
   if(p==='exhibition')return exhibition.section()
   if(p==='test'&&S.wizardStep>0&&S.exp?.experiment?.metadata?.studio)return S.exp.experiment.metadata.studio.mode
   return p
  },
  after(){
   if($('#lab-list')&&db){list();count()}
   if(fields())for(const [key,v] of Object.entries(draft[S.page]||{})){
    const input=fields().elements.namedItem(key)
    if(input&&input.type!=='checkbox')input.value=v
   }
   live();exhibition.auto()
  },
  live,recording,updateRecording,prepare:(e,sum)=>prepare(S,e,sum),
  simNav:()=>`<div class="lab-buttons lab-sim">${action('virtual','Virtual fluid laboratory')}<a class="btn btn-outline" href="/web/twin.html">3D digital twin ↗</a></div>`
 }
}
