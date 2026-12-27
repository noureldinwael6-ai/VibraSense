// All inference is server-side. The comparison curves are dimensionless illustrations.
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const n=(x,u='')=>Number.isFinite(x)?Number(x.toPrecision(4))+(u?' '+u:''):'Unresolved'
function plot(series,lo,hi,time,unit){
 const sx=x=>48+520*x/time,sy=y=>132-115*(y-lo)/(hi-lo||1)
 const curves=series.map(([points,color,dash])=>'<polyline stroke="'+color+'" fill="none" stroke-width="1.65" stroke-dasharray="'+(dash||'none')+'" points="'+points.map(([x,y])=>sx(x).toFixed(2)+','+sy(y).toFixed(2)).join(' ')+'"/>').join('')
 return '<svg class="d-plot" viewBox="0 0 590 162" role="img" aria-label="'+unit+' versus elapsed time"><path d="M48 17V132H568" stroke="#90a9ae" fill="none"/><g font-size="11" fill="#44606b"><text x="44" y="17" text-anchor="end">'+n(hi)+'</text><text x="44" y="134" text-anchor="end">'+n(lo)+'</text><text x="48" y="151">0</text><text x="300" y="151" text-anchor="middle">'+unit+'</text><text x="567" y="151" text-anchor="end">'+n(time,'s')+'</text></g>'+curves+'<line data-cursor x1="48" x2="48" y1="15" y2="132" stroke="#bd580c" stroke-dasharray="3 2"/></svg>'
}
const points=(r,i)=>r.map(p=>[p[0],p[i]])
function charts(d){
 const a=d.series
 if(!a?.length)return ''
 const range=d.residual_counts*1.96
 const start=a.map(p=>p[2]+range),end=a.map(p=>p[2]-range)
 const traces=[[points(a,1),'#007875'],[points(a,2),'#bc5507'],[points(a,3),'#536c82','6 4']]
 if(a[0][5]!=null)for(const sign of [-1,1])traces.push([a.map(p=>[p[0],p[3]+sign*p[5]]),'#8675ab','4 4'])
 const rmax=Math.max(range,1,...a.map(p=>Math.abs(p[4])))
 const ys=a.flatMap(p=>p.slice(1,4).concat([p[3]+(p[5]||0),p[3]-(p[5]||0)]))
 const time=a.at(-1)[0]
 return '<div class="d-chart"><b>Return to equilibrium</b><p class="d-key">● Observed XYZ projection　<span>● Response fit</span>　┄ Equilibrium'+(a[0][5]!=null?'　┄ Envelope':'')+'</p>'+
 plot(traces,Math.min(...ys,...end),Math.max(...ys,...start),time,'counts · elapsed seconds')+
 '<b>Residuals</b><p>Dashed limits show ±1.96 residual RMS as a guide to scatter.</p>'+
 plot([[points(a,4),'#08736c'],...[-1,1].map(s=>[[[0,s*range],[time,s*range]],'#8d709d','4 4'])],-rmax,rmax,time,'counts · elapsed seconds')+
 '<label>Inspect an observed sample<input type="range" data-inspect min="0" max="'+(a.length-1)+'" value="0"></label><output data-read></output></div>'
}
function illustrate(z,d){
 const time=d.natural_rad_s?10/d.natural_rad_s:10
 const a=Array.from({length:151},(_,i)=>{
  const t=i/15,q=Math.sqrt(Math.abs(1-z*z))
  const y=z===1?(1+t)*Math.exp(-t):z<1?Math.exp(-z*t)*(Math.cos(q*t)+z*Math.sin(q*t)/q):
     Math.exp(-t/(z+q))*(1-Math.expm1(-2*q*t)/(2*q*(z+q)))
  return [i*time/150,y]
 })
 const actual=d.natural_rad_s?d.series.filter(p=>p[0]<=time).map(p=>[p[0],(p[1]-p[3])/d.amplitude_counts]):[]
 const curves=[[a,'#8550ad','5 3']]
 if(actual.length>1)curves.unshift([actual,'#007875'])
 const y=actual.map(p=>p[1])
 return plot(curves,Math.min(-1,...y),Math.max(1.1,...y),time,'normalized amplitude')+
 '<p>Dashed purple is theoretical, released from rest. '+(actual.length>1?'Teal is measured, normalized by fitted amplitude.':'Illustration uses 1 rad/s. No measured natural frequency was resolved.')+'</p>'
}
function gauge(d){
 const pos=x=>100*x/(1+x)
 const band=d.ratio_interval
 return d.ratio==null?'<p>ζ is unresolved. A relaxation time alone cannot locate the critical boundary.</p>':
 '<div class="d-scale" aria-label="Ratio relative to the critical boundary"><span>0 · oscillatory</span><span>1 · critical</span><span>overdamped →</span></div>'+
 '<svg viewBox="0 0 500 25" class="d-plot"><path d="M0 12H250" stroke="#96d6cb" stroke-width="9"/><path d="M250 12H500" stroke="#edd2a6" stroke-width="9"/>'+
 (band?'<path d="M'+pos(band[0])*5+' 12H'+pos(band[1])*5+'" stroke="#3d588a" stroke-width="13"/>':'')+
 '<path data-guide visibility="hidden" stroke="#8550ad" stroke-width="3" d="M250 1V24"/><path d="M250 1V24"  stroke="#364c59" stroke-width="2"/><circle cx="'+Math.max(5,Math.min(495,pos(d.ratio)*5))+'" cy="12" r="5" fill="#113847"/></svg>'+
 '<p>ζ '+n(d.ratio)+' · Fit sensitivity '+(band?band.map(v=>n(v)).join(' – '):'unresolved')+' · Dark dot shows the fit. Purple line follows the theoretical slider below.</p>'
}
export function dampingPanel(d){
 if(!d)return ''
 const root=document.createElement('section')
 root.className='d-panel'
 const m=d.mechanics||{},cap=m.capability
 const support=cap?'<p><b>Evidence from this release</b><br>'+[
   ['Motion',cap.motion?'detected':'unresolved'],['Damping ratio',cap.regime?'identified':'unresolved'],
   ['Coefficient',cap.coefficient?'conditional':'unresolved'],['Viscosity',cap.validated?'in scope':cap.viscosity?'preliminary':'withheld']
 ].map(pair=>pair.join(' · ')).join('　')+'</p>':''
 const range=m.ideal_stokes_screen_cP?'<p>Ideal sphere sensitivity · '+m.ideal_stokes_screen_cP.map(v=>n(v)).join(' – ')+' cP equivalent. Wall effects, added mass, inertia and fluid history may invalidate this screen. No operating range has been certified.</p>':''
 const check=d.calibration_check||d.historical_curve
 const transfer=check?'<details><summary>Compare standards · '+(check.levels??check.reference_cP.length)+' matching levels</summary>'+
   '<p>'+esc(check.action||check.scope)+'</p>'+(check.models||[]).map(v=>'<p>'+esc(v.method)+' · mean interior error '+n(v.mean_absolute*100,'%')+' · worst '+n(v.worst*100,'%')+'</p>').join('')+
   (check.comparison_cP?'<p>Research comparison '+n(check.comparison_cP,'cP')+' · '+esc(check.selected||'linear')+' · model spread '+n(check.model_spread_cP,'cP')+'. Independent validation required.</p>':'<p>Interpolation withheld.</p>')+
   '<p>Each check withholds an entire interior reference level. Model spread is not a confidence interval.</p></details>':''
 const lines=[['Relaxation time',d.relaxation_s,'s'],['Settling time',d.settling_s,'s'],['Natural frequency',d.natural_hz,'Hz'],['Damped frequency',d.damped_hz,'Hz'],['Slow rate',d.slow_per_s,'/s'],['Fast rate',d.fast_per_s,'/s'],['Fit R²',d.r2,''],['Fresh rate',d.fresh_hz,'Hz'],['Equivalent damping',m.c_total_Ns_m,'N·s/m'],['Critical coefficient',m.c_critical_Ns_m,'N·s/m'],['Loss above air',m.fluid_equivalent_Ns_m,'N·s/m'],['Conditional slow limit',m.slow_approx_Ns_m,'N·s/m']]
 root.innerHTML='<small>DAMPING ANALYSIS</small><h2>'+esc(d.label)+'</h2><p>'+esc(d.reason)+'</p>'+gauge(d)+
 '<div class="d-values">'+lines.filter(l=>l[1]!=null).map(([k,x,u])=>'<div>'+k+'<strong>'+n(x,u)+'</strong></div>').join('')+'</div>'+
 '<p>'+esc(d.mechanism||'')+' '+esc(m.coefficient_scope||'')+'</p>'+
 (d.warnings?.length?'<p class="d-warn">'+d.warnings.map(esc).join('<br>')+'</p>':'')+
 support+transfer+'<p>'+esc(m.stiffness_warning||'')+' '+esc(m.limit||'')+' '+esc(d.action||'')+'</p>'+
 (d.series?'<details><summary>Explore waveform, residuals and theory</summary>'+charts(d)+
 '<label>Compare with an ideal response · ζ <output data-z>1</output><input type="range" min="0" max="4" step="0.01" value="1" data-ideal></label><div class="d-buttons">'+
 [[.2,'Under'],[1,'Critical'],[2,'Over']].map(([v,l])=>'<button type="button" data-demo="'+v+'">'+l+'</button>').join('')+'</div><div data-theory></div></details>':'')+
 '<details><summary>Parameters, range limits and fit comparisons</summary>'+range+'<p>Numbers omitted from the summary are unresolved or not applicable. The ideal steady Stokes screen is a sensitivity calculation only. An oscillatory or confined fluid may violate its assumptions.</p><pre>'+esc(JSON.stringify({...d,series:undefined},null,2))+'</pre></details>'
 const find=s=>root.querySelector(s),cursor=find('[data-inspect]'),slider=find('[data-ideal]')
 if(cursor){
   cursor.oninput=()=>{
     const a=d.series[cursor.value],x=48+520*a[0]/d.series.at(-1)[0]
     root.querySelectorAll('.d-chart [data-cursor]').forEach(p=>{p.setAttribute('x1',x);p.setAttribute('x2',x)})
     find('[data-read]').textContent=n(a[0],'s')+' · observed '+n(a[1])+' · fit '+n(a[2])+' · residual '+n(a[4],'counts')
   }
   slider.oninput=()=>{
     const z=Number(slider.value),guide=find('[data-guide]')
     if(guide){
       guide.setAttribute('d','M'+500*z/(1+z)+' 1V24')
       guide.setAttribute('visibility','visible')
     }
     find('[data-z]').value=slider.value
     find('[data-theory]').innerHTML=illustrate(z,d)
   }
   root.querySelectorAll('[data-demo]').forEach(b=>b.onclick=()=>{slider.value=b.dataset.demo;slider.oninput()})
   cursor.oninput();slider.oninput()
 }
 return root
}


export function trialPanel(u){
 const review=u?.trial_review
 if(!review?.items?.length)return ''
 const items=review.items.map(v=>{
   const id=esc(v.key.slice(0,8))
   const link=v.selected?'<b>'+id+' · selected</b>':'<a href="/web/bench.html?trial='+encodeURIComponent(v.key)+'" aria-label="Review saved trial '+id+'">'+id+' ↗</a>'
   const stats=Number.isFinite(v.samples)?esc(v.fresh)+' / '+esc(v.samples)+' fresh · '+n(v.duration_s,'s'):''
   return '<li'+(v.selected?' class="current"':'')+'><div>'+link+'<small>'+stats+'</small></div>'+
     '<div><strong>'+esc(v.label)+'</strong>'+(v.tip?'<small>'+esc(v.tip)+'</small>':'')+'</div>'+
     '<b>'+(Number.isFinite(v.diagnostic_cP)?n(v.diagnostic_cP,'cP'):'—')+'</b></li>'
 }).join('')
 const count=review.comparisons
 const next=count>=3&&!u.confirmed?' Confirm the same specimen before combining releases.':''
 return '<section class="trial-review" aria-label="Saved trials"><h3>'+review.items.length+' saved · '+count+' with a comparison</h3>'+
   '<p>'+review.recovered+' recovered for comparison. Individual values are preliminary and do not change calibration acceptance.'+next+'</p>'+
   '<ul>'+items+'</ul></section>'
}

export function fluidPanel(u){
 if(!u)return ''
 const match=u.fluid_match
 if(!match){
   const better=!u.dynamic_cP&&u.records?.find(r=>Number.isFinite(r.diagnostic_cP))
   return better?'<p class="fluid-alt">This attempt has no estimate. <a href="/web/bench.html?trial='+encodeURIComponent(better.key)+'">Open the usable release · '+esc(better.key.slice(0,8))+'</a></p>':''
 }
 const list=match.candidates||[],bank=u.knowledge?.comparison||{}
 const title=match.closest?'Closest match · '+match.closest:'Fluid identity unresolved'
 const reason=match.ambiguous?'Several fluids have similar properties. ':''
 const options=list.slice(1).map(r=>esc(r.label)).join(' · ')
 return '<section class="fluid-panel" aria-label="Fluid comparison"><small>PROPERTY COMPARISON · TENTATIVE</small><h2>'+esc(title)+'</h2>'+
   '<p>'+reason+esc(match.action)+' '+esc(match.caution)+'</p>'+
   (options?'<p><b>Other possibilities</b> · '+options+'</p>':'')+
   '<details><summary>Why these matches?</summary>'+
   '<p>Viscosity is estimated from the recording before comparing fluids. The search compares viscosity, independently entered density and measured temperature. The sample name is ignored. Listed recipes are examples, not measured concentrations.</p>'+
   (match.compared?'<p>'+match.compared+' comparisons at or near this temperature · '+match.local_standards+' local standards'+(match.density_uncertainty?' · entered density uncertainty '+n(match.density_uncertainty,'kg/m³'):'')+'</p>':'')+
   list.map(r=>'<p><b>'+esc(r.label)+'</b> · '+n(r.reference_cP,'cP')+' at '+n(r.temperature_C,'°C')+' · '+n(r.density_kg_m3,'kg/m³')+' · '+esc(r.source)+'</p>').join('')+
   '<p>V5 uses tabulated references. V6 and Recipes include calculated properties. Simulated results are separate from accepted reference releases.</p></details>'+
   (bank.methods?.length?'<details><summary>Calibration evidence · '+bank.methods.length+' methods checked</summary><p>'+bank.project_profiles+' project profiles share '+bank.project_sources+' original recordings. '+esc(bank.warning)+'</p>'+
      bank.methods.map(x=>'<p><b>'+esc(x.origin)+' · '+esc(x.method)+'</b> · '+(x.linear_cP?n(x.linear_cP,'cP')+' exploratory comparison':esc(x.reason||'Withheld'))+'</p>').join('')+'</details>':'')+
   '</section>'
}
