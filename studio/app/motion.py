"""MOTION1 PC analysis. Raw rows and original device metadata stay untouched."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import numpy as np
from scipy.ndimage import median_filter
from scipy.signal import find_peaks
from scipy.stats import theilslopes
from . import acquisition, adaptive

VERSION = 'motion-1'
CUE = 10.0

def center(x):
    mid = np.median(x, axis=0)
    return mid, 1.4826 * np.median(abs(x-mid), axis=0)

def phases(t, b, output):
    # Data from the instrument clock only. Never fill missing or clipped XYZ here.
    rest = (t >= .15) & (t < 3.85)
    if rest.sum() < 180 or np.max(np.diff(t[rest])) > .18:
        return 'Too few fresh rest readings. Check the live sensor and repeat.'
    windows = [b[(t >= a) & (t < a+.6)] for a in np.arange(.2, 3.5, .6)]
    if any(len(w) < 25 for w in windows):
        return 'Rest coverage is uneven. Check the sensor link.'
    # Equal time blocks keep a busier half-cycle from dominating the center.
    centers = np.array([np.mean(np.clip(w,*np.quantile(w,[.05,.95],axis=0)),axis=0) for w in windows])
    eq = np.median(centers,axis=0)
    _, spread = center(b[rest])
    drift = np.linalg.norm(np.mean(centers[-2:],0)-np.mean(centers[:2],0))
    output.update(rest_xyz=eq.tolist(),rest_mad_counts=spread.tolist(),
                  rest_n=int(rest.sum()),rest_drift_counts=float(drift))
    return departure(t,b,output,eq,spread,drift,5.1,18)


def held_release(t,b,output,refs):
    # RAW1 starts while already held. Use the independently saved rest, never
    # the first seconds of the release or the caller's planned displacement.
    rest = refs.get('return',refs['eq'])
    eq = np.asarray(rest[:3])
    spread = np.asarray(rest[3:])
    held = np.asarray(refs['stretch'][:3])
    output.update(rest_xyz=rest[:3],rest_mad_counts=rest[3:],saved_hold_xyz=held.tolist(),
                  reference_source='saved reference windows',rest_spread_kind='sample SD')
    if 'neg' in refs and np.dot(held-eq,np.asarray(refs['neg'][:3])-eq)>=0:
        return 'Opposite holds do not bracket equilibrium. Check direction and alignment.'
    if 'return' in refs and np.linalg.norm(eq-np.asarray(refs['eq'][:3]))>100:
        return 'Rest position changed between holds. Inspect the raw readings.'
    latest=output.get('return_s') or output['cue_s']+adaptive.RETURN_WAIT
    # A guided pull may include a pause or a correction before the operator
    # confirms the mark. Only search for release after that confirmation.
    earliest=max(.75,refs.get('stretch_requested_s',0.)+.60)
    state = departure(t,b,output,eq,spread,0.,earliest,latest)
    if isinstance(state,str):
        state=slow_departure(t,b,output,eq,spread,held,state)
    if not isinstance(state,str):
        if np.linalg.norm(held-output['hold_xyz'])>max(100,.12*np.linalg.norm(held-eq)):
            return 'Pre-release field differs from the saved stretch. Review the raw recording.'
    return state


def slow_departure(t,b,output,eq,spread,held,failure):
    """Require a real plateau, directional movement and sustained return after the cue."""
    cue=output.get('cue_s')
    if cue is None:
        return failure
    d=held-eq
    sep=np.linalg.norm(d)
    if sep<max(30,10*np.linalg.norm(spread)):
        return failure
    y=(b-eq)@d/(sep*sep)
    before=(t>=cue-.6)&(t<=cue)
    if before.sum()<40 or np.quantile(abs(y[before]-1),.90)>.08:
        return failure
    level=np.median(y[before])
    noise=max(.001,1.4826*np.median(abs(y[before]-level)))
    smooth=median_filter(y,size=9,mode='nearest')
    crossed=np.flatnonzero((t>=cue)&(t<cue+adaptive.RETURN_WAIT)&(smooth<level-max(.04,6*noise)))
    if not len(crossed):
        return failure
    i=int(crossed[0])
    j=int(np.searchsorted(t,cue))
    if i-j<6 or len(y)-i<150 or np.min(smooth[i:])<-.12:
        return failure
    knots=np.array([np.median(seg) for seg in np.array_split(smooth[i:],10)])
    if (knots[-1]>.7 or np.max(np.diff(knots))>max(.025,5*noise)
            or np.sum(np.diff(knots)<-.005)<3 or np.max(np.diff(t[j:i+50]))>.065):
        return failure
    prior=np.flatnonzero(smooth[j:i]>level-max(.005,2*noise))
    if not len(prior):
        return failure
    onset=j+int(prior[-1])
    side=b[i:]-eq-np.outer(y[i:],d)
    lateral=np.quantile(np.linalg.norm(side,axis=1),.90)/sep
    if lateral>.18:
        return failure
    output.update(hold_xyz=np.median(b[before],axis=0).tolist(),release_s=float(t[onset]),
                  stroke_counts=float(sep),hold_ratio=float(noise),side_ratio=float(lateral),
                  release_evidence='observed gradual return',crossing_s=float(t[i]))
    return onset,smooth


def departure(t,b,output,eq,spread,drift,earliest,latest):
    smooth = median_filter(b,size=(5,1),mode='nearest')
    # Look for a plateau followed by sustained motion back toward the *measured*
    # center. The norm and dot product work for either polarity and tilted boards.
    noise = max(1.,np.linalg.norm(spread))
    for i in np.flatnonzero((t>=earliest)&(t<=latest)):
        # Cheap screening first, so no-release captures are inexpensive too.
        j, k, u, v = np.searchsorted(t,t[i]+np.array([-.68,-.09,.04,.75]))
        if k-j<34 or v-i<25 or v>=len(t) or u>=len(t):
            continue
        if np.linalg.norm(smooth[k-1]-smooth[i]) < .03*np.linalg.norm(smooth[k-1]-eq):
            continue
        if np.max(np.diff(t[j:v]))>.065 or t[i]-t[j]<.60:
            continue
        hold, sigma = center(b[j:k])
        d = hold-eq
        sep = np.linalg.norm(d)
        if sep<max(15,5*noise,8*np.linalg.norm(sigma),6*drift):
            continue
        p = (smooth[j:v]-eq)@d/(sep*sep)
        pre = p[:k-j]
        jitter = float(np.median(abs(pre-1))*1.4826)
        if np.quantile(abs(pre-1),.9)>.12 or jitter>.055:
            continue
        threshold = max(.065,4*jitter)
        if np.median(p[i-j:u-j])>1-threshold or np.min(p[i-j:u-j])<-.45:
            continue
        if np.min(p[i-j:])>.58 or np.sum(p[i-j:]<.76)<10:
            continue
        # Estimate onset at the edge of the hold, not at a fixed cue or at the peak.
        prev = np.flatnonzero(p[:i-j+1]>=1-max(.016,2*jitter))
        if not len(prev):
            continue
        onset = j+int(prev[-1])
        if t[i]-t[onset]>.25 or t[onset]-t[j]<.39:
            continue
        residual = b[onset:v]-eq
        side = residual-np.outer(residual@d/(sep*sep),d)
        lateral = np.quantile(np.linalg.norm(side,axis=1),.90)/sep
        output.update(hold_xyz=hold.tolist(),hold_mad_counts=sigma.tolist(),
                      hold_n=int(k-j),hold_bounds_s=[float(t[j]),float(t[k-1])],
                      release_s=float(t[onset]),crossing_s=float(t[i]),stroke_counts=float(sep),
                      decision_s=float(t[min(v+1,len(t)-1)]),
                      rest_ratio=float(noise/sep),hold_ratio=jitter,side_ratio=float(lateral))
        return onset, (smooth-eq)@d/(sep*sep)
    return 'No clear hold followed by a return. Pull to a distinct mark and pause briefly before release.'

def cycles(t,y,f,r):
    # Same-polarity turns reduce sensitivity to an asymmetric field. Never fit
    # through an outage or report a mechanical damping coefficient from counts.
    limit = max(.025, 2*r['hold_ratio'])
    peaks,_ = find_peaks(y,prominence=limit,distance=12)
    peaks = peaks[y[peaks]>limit][:18]
    if len(peaks)<3:
        return
    intervals = np.diff(t[peaks])
    period = float(np.median(intervals))
    if not .15<=period<=3 or np.max(abs(intervals/period-1))>.27:
        r['warnings'].append('Peak spacing varies. Frequency and decay withheld.')
        return
    f.update(period_s=period, frequency_hz=1/period)
    if len(peaks)>=4:
        slope,_,lo,hi = theilslopes(np.log(y[peaks]),t[peaks])
        if slope<0 and hi<0:
            f['magnetic_decay_index_per_s']=float(-slope)
            r['decay_slope_bounds']=[float(-hi),float(-lo)]

def release_library():
    import gzip,hashlib
    folder=Path(__file__).resolve().parents[1]/'assets/priority'
    info=json.loads((folder/'virtual-import.json').read_bytes())
    data=(folder/'cases.json.gz').read_bytes()
    expected='61714d77fe62e48a17a7777fac0cfed39a7309051e021f73f537c73bba78ba0c'
    if not hashlib.sha256(data).hexdigest()==info['included']['Windows/_internal/assets/priority/cases.json.gz']==expected:
        raise ValueError('Virtual library hash mismatch.')
    return dict(report=info,cases=json.loads(gzip.decompress(data)),rig=json.loads((folder/'rig.json').read_bytes()))


def bottom_coverage(e,mm,temperature):
    """These V3 cases are summary records. Never synthesize XYZ or a rig from their parameters."""
    data=release_library()
    cases=data['cases']
    available=sorted({r['stroke_mm'] for r in cases})
    out=dict(origin='virtual',library='V3',source_hash=data['report']['sha256'],
             available_mm=available,counts={})
    if not mm or mm not in available or temperature is None:
        out['note']='Bottom-mounted V3 coverage needs a measured mark at '+', '.join(f'{v:g}' for v in available)+' mm and consistent probe temperatures.'
        return out
    for hypothesis in sorted({x['geometry_hypothesis'] for x in cases}):
        group=[x for x in cases if x['geometry_hypothesis']==hypothesis and x['stroke_mm']==mm]
        # Count nearby cases for planning only. No interpolation or viscosity fit from these summaries.
        out['counts'][hypothesis]=sum(abs(x['true_density']-e['density'])<=5 and
                                      x['temperature_C'] is not None and abs(x['temperature_C']-temperature)<=.5
                                      for x in group)
    counts=', '.join(k.replace('_hypothesis','').replace('_',' ')+f' {v}' for k,v in out['counts'].items())
    out['note']=(f'Bottom-mounted V3 simulations at {mm:g} mm within 5 kg/m³ and 0.5 °C of this attempt · '
                 +counts+'. These are separate geometry hypotheses. Summary data cannot establish a waveform match.')
    return out


def virtual(t,y,e,mm,temperature):

    """Archive-only shape comparison. No candidate has physical decision weight."""
    if e['kind']=='air':
        return {'note':'Air baseline. No liquid comparison.'}
    shape_only=not mm or temperature is None
    if t[-1]<8 or np.max(np.diff(t[t<=8.1]))>.065:
        return {'note':'Need eight continuous seconds after departure.'}
    from engines.mathlab import banks
    from .capacity import heavy
    results=[]
    with heavy():
        for twin in (False,True):
            name='Twin' if twin else 'MathLab'
            try:
                bank=banks.load(twin)
                rho=e['density']
                a=bank['stroke_mm' if twin else 'amp']
                banks.support(bank,rho,mm or a[0])
                mu=bank['mu_cP' if twin else 'mu']
                grid=bank['time_s' if twin else 't']
                waves=bank['waves' if twin else 'magnetic']
                if grid[0]<t[0] or grid[-1]>t[-1]:
                    raise ValueError('Incomplete time coverage.')
                def bracket(axis,x):
                    j=max(0,int(np.searchsorted(axis,x))-1)
                    w=float((x-axis[j])/(axis[j+1]-axis[j]))
                    return [(j,1-w),(j+1,w)]
                observed=np.interp(grid,t,y)
                error=None
                for stroke in ([mm] if mm else a):
                    predicted=sum(w*v*waves[:,i,j] for i,w in bracket(bank['rho'],rho)
                                  for j,v in bracket(a,stroke))
                    err=np.sqrt(np.mean((predicted-observed)**2,axis=-1))
                    error=err if error is None else np.minimum(error,err)
                if not np.isfinite(error).all():
                    raise ValueError('Invalid simulated waveform.')
                p,q=np.unravel_index(error.argmin(),error.shape)
                rms=float(error[p,q])
                # A display heuristic, not a calibrated probability interval.
                near=mu[error.min(axis=0)<=rms+.025]
                entry=dict(bank=name,rms=rms,profiles=int(len(predicted)),
                           source_hash=banks.ORIGINS['current/inverse_ensemble.npz' if twin else 'data/wave_bank.npz']['sha256'])
                if shape_only:
                    entry['note']='Shape only. Supply measured stroke and consistent probe temperatures for cP candidates.'
                elif rms>.10:
                    entry['note']='Poor shape agreement. No viscosity match.'
                else:
                    entry.update(nearest_cP=float(mu[q]),span_cP=[float(near.min()),float(near.max())],
                                 edge=bool(q in (0,len(mu)-1)))
                    if e['kind']=='known' and e.get('reference_cp'):
                        entry['difference_from_reference_cP']=float(mu[q]-e['reference_cp'])
                results.append(entry)
            except (ValueError,KeyError,OSError) as exc:
                results.append(dict(bank=name,note=str(exc)[:160]))
    return dict(rows=results,note='Historical scalar waveform comparisons only. Sensor pose, geometry and temperature response are unverified.')

def fingerprint(rows):
    return hashlib.sha256(json.dumps(rows,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def analyze(exp,meta,rows):
    timing=acquisition.timing(rows)
    r=dict(version=VERSION,warnings=[],cue_s=CUE,physical_cP=None,usable=False)
    f=dict(timing=timing,sample_rate_hz=timing['fresh_hz'],max_gap_ms=timing['max_fresh_gap_ms'],fatal=[])
    temps=[acquisition.temperature(meta.get(k)) for k in ('temp_start','temp_end')]
    temp=sum(temps)/2 if None not in temps and abs(temps[0]-temps[1])<=2 else None
    mm=meta.get('stretch_mm') or None
    r.update(measured_mm=mm,probe_c=temps,ticks_sha256=fingerprint(rows))
    f['measured_release_mm']=mm
    a=dict(source='physical',method=exp['method'],temperature_c=temp,motion=r,chart=[])
    def finish(msg):
        r['message']=msg
        return f,a,False,msg
    pc=meta.get('protocol')==adaptive.PROTOCOL
    observed=pc and adaptive.observed_capture(meta)
    if pc:
        r.update(cue_s=meta.get('cue_s'),pc_hold=True)
        wire=meta.get('raw_recording') or {}
        if meta['reason']=='RAW_MOTION_ONLY':
            return finish('Already swinging when the hold was checked. Motion saved without a release time. Start the next attempt at rest.')
        if observed:
            r.update(return_s=wire['return_s'],observed_before_cue=True)
            r['warnings'].append('Return observed before the PC cue. Review only. Wait for Release now next time.')
        elif r['cue_s'] is not None:
            r['warnings'].append('Raw hold with a PC cue. Estimated references cannot qualify a calibration release.')
        if wire.get('stop_reason') in ('NO_REST','NO_HOLD','NO_RETURN','NO_RELEASE_REQUEST'):
            message={'NO_REST':'Rest kept shifting. Let the ball settle before pulling.',
                     'NO_RELEASE_REQUEST':'Stretch saved, but Record release was not pressed in time.',
                     'NO_HOLD':'No clear hold. Pause at the measured mark until Release now.',
                     'NO_RETURN':'No return detected after the cue. Check for sticking or contact.'}
            return finish(message[wire['stop_reason']]+' All received readings saved.')
    expected='RAW_HOLD_DONE' if pc else 'MOTION_DONE'
    if (not observed and meta['reason']!=expected) or meta.get('operator_cancelled') or meta.get('unbound'):
        return finish('Interrupted or unbound attempt. Raw ticks kept separately.')
    if not rows or timing['sequence_errors'] or timing['timestamp_errors']:
        return finish('Missing sequence or invalid timestamps. Inspect the raw record.')
    data=np.asarray(rows,dtype=np.int64)
    rail=abs(data[:,2:5]).max(axis=1)>=32760
    good=(data[:,6]==1)&((data[:,5]&3)==1)&~rail
    t=data[good,1]/1e6
    b=data[good,2:5].astype(float)
    r['usable_ticks']=int(len(t))
    if len(t)<200:
        return finish('Too few fresh samples. Check the sensor status and connection.')
    if np.max(abs(b))>=18000:
        r['warnings'].append('Strong field. The waveform is saved. Check the gap and sensor response.')
    if timing['overflow'] or timing['bus_errors'] or not good.all():
        r['warnings'].append('Invalid ticks are in the raw file and excluded from the estimate.')
    if temp is None:
        r['warnings'].append('Temperature pair missing or inconsistent. Check the probe.')
    state=held_release(t,b,r,meta['references']) if pc else phases(t,b,r)
    if isinstance(state,str):
        return finish(state)
    start,y=state
    # Last sample needed for the evidence window, distinct from the backdated onset.
    # Gradual returns need the full tail. This is device-time lookahead, not host latency.
    r.setdefault('decision_s',float(t[-1]))
    r['decision_latency_s']=r['decision_s']-r['release_s']
    r['onset_resolution_s']=float(np.max(np.diff(t[max(0,start-2):start+3])))
    r['release_index']=int(data[good,0][start])
    f['release_time_s']=r['release_s']
    if r['cue_s'] is not None and abs(r['release_s']-r['cue_s'])>.6:
        r['warnings'].append('Release differs from the cue. Timing follows the observed movement.')
    t=t[start:]-t[start]
    y=y[start:]
    gaps=np.flatnonzero(np.diff(t)>.065)
    if len(gaps):
        end=gaps[0]+1
        t,y=t[:end],y[:end]
        r['warnings'].append('Long gap. Only the uninterrupted segment is analyzed.')
    a['chart']=np.column_stack([t,y])[::2].tolist()
    if t[-1]<5:
        return finish('Short continuous decay. Inspect the saved waveform and repeat.')
    window=t<=5
    x=np.r_[t[window],5.] if t[window][-1]<5 else t[window]
    z=np.interp(x,t,y)**2
    f['E5_signal_s']=float(np.sum(np.diff(x)*(z[1:]+z[:-1])/2))
    tail=float(np.median(y[t>=t[-1]-1]))
    r['tail_offset']=tail
    if r['side_ratio']>.18 or abs(tail)>.18:
        return finish('Large sideways signal or shifted center. Check alignment, contact and settling.')
    if timing['overflow'] or np.any(data[:,6]==3) or rail.any():
        return finish('Clipping or overflow. Increase the sensor gap before repeating.')
    if len(y)<300 or (np.diff(t)>.035).mean()>.04 or len(t)/t[-1]<65:
        return finish('Sparse samples. Inspect the sensor rate before fitting.')
    bins=[y[(t>=s)&(t<s+1)] for s in range(int(t[-1]))]
    spans=[np.quantile(w,.95)-np.quantile(w,.05) for w in bins if len(w)>20]
    if any(v>min(spans[:i])+.24 for i,v in enumerate(spans) if i>=2):
        return finish('Motion grew again. Check for a second touch or a second release.')
    if abs(y[0]-1)>.15 or max(abs(y))>1.55:
        return finish('Unusual release amplitude. Inspect the trace for slip or a second pull.')
    cycles(t,y,f,r)
    r['usable']=True
    try:
        r['virtual']=virtual(t,y,exp,mm,temp)
    except Exception as exc:
        r['virtual']={'note':'Comparison unavailable. '+str(exc)[:120]}
    if exp['kind']!='air':
        try:
            r['virtual']['coverage']=bottom_coverage(exp,mm,temp)
        except (ValueError,KeyError,TypeError,OSError):
            r['virtual']['coverage']={'note':'Bottom-mounted V3 coverage unavailable.'}
    return finish('Motion estimate saved for comparison. Physical viscosity remains unverified.')
