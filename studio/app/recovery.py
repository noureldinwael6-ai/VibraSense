"""M8.4B local diagnostics. Never save a trial, alter an event or create a calibration."""
import math

import numpy as np
from scipy.signal import find_peaks

from .preprocessing import _runs

VERSION='M8.4B-1'
LIMITS=dict(prominence_sigma=8.,max_shape_rms=.12,decay_swing_sigma=20.,
            min_half_samples=4,period_turns=4,frequency_turns=6,
            max_period_deviation=.12,max_section_spread=.10,min_fall=.15,min_r2=.90,
            max_rebound=.15,max_decay_spread=.30)


def decision(unit,reason,value=None,*,status='diagnostic',**details):
    return dict(status='withheld' if value is None else status,value=value,unit=unit,
                reason=reason,**details)


def _decay(t,y,rows,noise):
    """Fit log half-swing versus actual midpoint time. Never span two separate runs."""
    mid=(t[1:]+t[:-1])/2
    amplitude=np.abs(np.diff(y))/2
    # Selecting extrema inflates late, noise-dominated amplitudes. Stop before that bias flattens the slope.
    weak=np.flatnonzero(2*amplitude<LIMITS['decay_swing_sigma']*noise)
    end=int(weak[0]) if len(weak) else len(amplitude)
    if end<5:return None,'Need five consecutive half-swings well above noise.'
    if end<len(amplitude) and np.max(amplitude[end:])>1.3*amplitude[end-1]:
        return None,'Motion resumes after the envelope weakens.'
    mid,amplitude=mid[:end],amplitude[:end]
    if np.any(amplitude[1:]>(1+LIMITS['max_rebound'])*amplitude[:-1]):
        return None,'Swing amplitude grows again.'
    if amplitude[-1]>(1-LIMITS['min_fall'])*amplitude[0]:
        return None,'Insufficient observed amplitude loss.'
    x=mid-mid.mean()
    z=np.log(amplitude)
    z-=z.mean()
    slope=float(x@z/(x@x))
    r2=1-float(np.sum((z-slope*x)**2)/(z@z))
    if slope>=0 or r2<LIMITS['min_r2']:
        return None,'Log amplitude does not follow a stable falling line.'
    return dict(rate_per_s=-slope,r2=r2,start=int(rows[0]),stop=int(rows[end]+1),
                swings=end,first_amplitude=amplitude[0],
                last_amplitude=amplitude[-1]),'Falling log half-swing envelope.'


def _shape(t,y,positions):
    """Screen the observed interior of each swing, not just fortuitously spaced extrema."""
    length=np.diff(positions)
    group=np.repeat(np.arange(len(length)),length)
    k=np.arange(positions[0],positions[-1])
    left,right=positions[group],positions[group+1]
    phase=(t[k]-t[left])/(t[right]-t[left])
    delta=y[right]-y[left]
    position=(y[k]-y[left])/np.where(delta==0,1,delta)
    residual=position-.5*(1-np.cos(np.pi*phase))
    return np.sqrt(np.bincount(group,weights=residual**2)/length)


def _consistent(t,sign,positions,shape):
    """Partition alternating observed turns without averaging across a change of rhythm."""
    half=np.diff(t)
    cycle=t[2:]-t[:-2]
    valid=(np.diff(sign)!=0)&(np.diff(positions)>=LIMITS['min_half_samples'])
    valid &= shape<=LIMITS['max_shape_rms']
    i=0
    while i+LIMITS['period_turns']<=len(t):
        base=(cycle[i]+cycle[i+1])/2
        j=i+1
        while j<len(t):
            if (not valid[j-1] or not .27*base<=half[j-1]<=.73*base or
                    (j>=i+2 and abs(cycle[j-2]/base-1)>LIMITS['max_period_deviation'])):
                break
            j+=1
        if j-i>=LIMITS['period_turns']:
            yield i,j
            i=j
        else:i+=1


def _sections(s,y,noise,eligible,*,ruler=False):
    # A previously screened one/two-row bridge can preserve timing between observed
    # turns. Remove every interpolated value before looking for extrema or fitting.
    support=eligible & (s['retained']|s['reconstructed'])
    edge=np.r_[True,np.diff(s['segment'])!=0]
    sections=[]
    for a,b in _runs(support,edge):
        if b-a<14:continue
        rows=a+np.flatnonzero(s['retained'][a:b])
        signal=y[rows]
        if len(rows)<14 or np.ptp(signal)<noise*LIMITS['prominence_sigma']:continue
        peaks=[find_peaks(k*signal,prominence=noise*LIMITS['prominence_sigma'],wlen=2001)[0]
               for k in (1,-1)]
        order=np.argsort(np.concatenate(peaks))
        positions=np.concatenate(peaks)[order]
        if len(positions)<LIMITS['period_turns']:continue
        sign=np.repeat([1,-1],list(map(len,peaks)))[order]
        turns=rows[positions]
        times_s=(s['tick_us'][rows]-s['tick_us'][a])*1e-6
        shape=_shape(times_s,signal,positions)
        t=times_s[positions]
        for i,j in _consistent(t,sign,positions,shape):
            k=turns[i:j]
            times=t[i:j]
            values=y[k]
            periods=times[2:]-times[:-2]
            period=float(np.median(periods))
            start,stop=int(k[0]),int(k[-1]+1)
            retained=int(s['retained'][start:stop].sum())
            if retained<.9*(stop-start) or np.min(abs(np.diff(values)))<LIMITS['prominence_sigma']*noise:continue
            fit,reason=_decay(times,values,k,noise)
            # A weak tail can still time cycles without supporting an amplitude slope.
            strong_swings=int(np.count_nonzero(abs(np.diff(values))>=LIMITS['decay_swing_sigma']*noise))
            if ruler and (np.any(values*sign[i:j]<=noise) or np.ptp(periods)>.1*period):
                fit,reason=None,'Need alternating resolved motion about equilibrium at a steady period.'
            sections.append(dict(start=start,stop=stop,observations=retained,skipped=stop-start-retained,
                                 turn_rows=k.tolist(),max_shape_rms=shape[i:j-1].max(),period_s=period,
                                 period_range_s=[periods.min(),periods.max()],
                                 frequency_hz=1/period if len(k)>=LIMITS['frequency_turns'] else None,
                                 strong_swings=strong_swings,envelope=fit,decay_reason=reason))
    return sections


def _combine(sections):
    """Keep local evidence even if incompatible sections rule out a single result."""
    if not sections:
        reason='No supported stretch has four alternating, consistently spaced turns above noise.'
        return decision('s',reason),decision('Hz',reason),decision('1/s',reason)
    resolved=[s for s in sections if s['frequency_hz'] is not None]
    periods=np.array([s['period_s'] for s in (resolved or sections)])
    reason='Local periods disagree. Inspect individual stretches instead of averaging them.'
    if np.ptp(periods)>LIMITS['max_section_spread']*np.median(periods):
        period=decision('s',reason)
    else:
        period=decision('s','Median same-direction spacing across stretches with six or more turns.'
                        if resolved else 'Only short stretches with four or five consistent turns.',
                        float(np.median(periods)))
    frequency=decision('Hz','Need six consistent turns in a single stretch for frequency.')
    if resolved:
        if period['value'] is None:
            return period,decision('Hz',reason),decision('1/s',reason)
        frequency=decision('Hz','Reciprocal period from stretches with at least six alternating turns.',
                           1/period['value'])
    supported=[s for s in resolved if s['strong_swings']>=5]
    fits=[s['envelope'] for s in supported if s['envelope']]
    if not fits:
        decay=decision('1/s',supported[0]['decay_reason'] if supported else 'Need five half-swings well above noise.')
    elif len(fits)!=len(supported):
        decay=decision('1/s','The well-resolved stretches do not all support a falling envelope.')
    else:
        rates=[f['rate_per_s'] for f in fits]
        if np.ptp(rates)>LIMITS['max_decay_spread']*np.median(rates):
            decay=decision('1/s','Local envelope slopes disagree. See the separate fits.')
        else:
            decay=decision('1/s','Median local exponential amplitude loss on well-resolved swings only.',
                           float(np.median(rates)),fit_ranges=[[f['start'],f['stop']] for f in fits])
    return period,frequency,decay


def _drop(s,report,noise):
    """Direct interval between two sustained levels for a referenced non-oscillating fall."""
    reason='Need a continuous, referenced fall from 80% to 40% of the held signal.'
    rep=report['representation']
    if rep['selected']!='weighted' or report['release_row'] is None or noise>.025:
        return decision('s',reason)
    y=s['signal']*report['references']['sign']
    start=report['release_row']
    edge=np.r_[True,np.diff(s['segment'])!=0]
    good=s['retained'] & (np.arange(len(y))>=start)
    for a,b in _runs(good,edge):
        if b-a<15 or y[a]<.9:continue
        crossed=[]
        for level in (.8,.4):
            below=y[a:b]<=level
            idx=np.flatnonzero(below[:-2]&below[1:-1]&below[2:])
            if not len(idx):break
            crossed.append(a+int(idx[0]))
        if len(crossed)!=2:continue
        lo,hi=crossed
        if hi-lo<8 or hi+5>=b:continue
        fall=y[a:hi+6]
        if (np.max(fall)>1.15 or np.min(y[a:b])<-.08 or
                np.max(fall-np.minimum.accumulate(fall))>max(.04,5*noise)):continue
        return decision('s','Observed 80% to 40% crossing interval. Local magnetic response only.',
                        float(s['tick_us'][hi]-s['tick_us'][lo])*1e-6,start=lo,stop=hi+1)
    return decision('s',reason)


def _physical(report,s,source,results):
    reason=report.get('displacement_status','No rechecked physical ruler for this source.')
    results['displacement']=decision('mm',reason)
    results['velocity']=decision('m/s','Velocity requires a continuous rechecked displacement trace.')
    results['mechanical_damping']=decision('1/s','Magnetic amplitude loss cannot establish mechanical damping.')
    receipt=report.get('ruler')
    if (not receipt or source.get('origin')!='physical' or not source.get('accepted')
            or 'displacement_mm' not in s or not s['retained'].all() or report['timing_breaks']):return []
    z=s['displacement_mm']
    u=receipt['uncertainty_mm']
    if not np.isfinite(z).all() or np.ptp(z)<=2*u:
        results['displacement']=decision('mm','Excursion does not resolve twice the ruler uncertainty screen.')
        return []
    results['displacement']=decision('mm','Full signed ruler excursion, peak to peak.',float(np.ptp(z)),
                                     start=0,stop=len(z),uncertainty_mm=u,revision=receipt['revision'])
    dt=np.diff(s['tick_us'])
    speed=source.get('recorded_speed_m_s')
    if (isinstance(speed,(float,int)) and math.isfinite(speed) and speed>=0 and len(z)>=100
            and np.max(abs(dt-np.median(dt)))<=.1*np.median(dt)):
        results['velocity']=decision('m/s','Saved filtered speed estimate, 99th percentile on the rechecked trace.',
                                     speed,start=10,stop=len(z)-10)
    else:
        results['velocity']=decision('m/s','Missing saved derivative or excessive variation in sample timing.')
    onset=report['release_row']
    if onset is None:
        results['mechanical_damping']=decision('1/s','No supported release for a displacement envelope.')
        return []
    sections=_sections(s,z,max(u,1e-9),np.arange(len(z))>=onset,ruler=True)
    beta=_combine(sections)[2]
    if beta['value'] is not None:
        beta.update(status='conditional',reason='Ruler amplitude decay β under a linear damped-oscillator assumption.')
    results['mechanical_damping']=beta
    return sections


def _viscosity(results,source,experiment):
    """Only cite a separately verified, current sample report. Recovery never supplies its inputs."""
    why='A single recovered waveform cannot establish a calibrated sample viscosity.'
    results['dynamic_viscosity']=decision('cP',why)
    results['kinematic_viscosity']=decision('cSt','Need supported dynamic viscosity and independent sample density.')
    if (not experiment or source.get('origin')!='physical' or not source.get('accepted')
            or results['recording']['status']!='complete'):return
    mu=experiment.get('viscosity_cP')
    revision=experiment.get('model_revision')
    if (experiment.get('status')!='empirical estimate' or not revision or not isinstance(mu,(float,int))
            or not math.isfinite(mu) or mu<=0):
        results['dynamic_viscosity']=decision('cP',experiment.get('limitation') or why)
        return
    detail=dict(status='sample estimate',model_revision=revision,trial_ids=experiment['trial_ids'])
    results['dynamic_viscosity']=decision('cP','Current empirical sample report using accepted trials only.',mu,**detail)
    density=experiment.get('density')
    nu=experiment.get('kinematic_cSt')
    if (isinstance(density,(int,float)) and math.isfinite(density) and density>0 and
            isinstance(nu,(int,float)) and math.isfinite(nu) and nu>0 and math.isclose(nu,1000*mu/density)):
        results['kinematic_viscosity']=decision('cSt','Current sample estimate checked against measured density.',
                                               nu,density_kg_m3=density,**detail)


def recover(report,s,source,experiment=None):
    """Attach evidence indices to the derived table only. No changes to masks, stages or source."""
    n=report['rows']
    complete=source.get('session_complete')
    missing=n-report['observed']
    intact=complete is True and missing==0 and report['timing_breaks']==0
    status='complete' if intact else 'unknown' if complete is None and not missing and not report['timing_breaks'] else 'incomplete'
    reason=('Recording ended normally.' if complete is True else
            'Recording stopped early or has an unknown tail.' if complete is False else 'End condition unavailable.')
    reason+=f" {missing} unavailable observations and {report['timing_breaks']} timing breaks."
    results=dict(recording=dict(status=status,value=report['observed'],unit='observations',reason=reason,
                                total=n,start=0,stop=n))
    notes=[]
    if source.get('origin') in ('demo','synthetic'):notes.append('Practice or simulated input. No physical validation.')
    if source.get('origin')=='recorded export':notes.append('Historical export. Sensor freshness is unknown.')
    if missing or report['reconstructed']:
        notes.append('Reconstructed values and missing vectors are excluded from the fits.')
    if report['flag_counts'].get('STRONG_FIELD'):
        notes.append('Strong field advisory. Magnetic linearity is unverified.')
    if report['flag_counts'].get('SKIPPED_CONVERSION'):
        notes.append('Sensor reports skipped conversions. Completion describes stored observations only.')
    rep=report['representation']
    if rep['selected']!='weighted':
        notes.append('No usable reference pair. Timing and amplitude loss refer only to the selected magnetic signal.')
    if any(r.get('status')!='estimated' for r in source.get('reference_history',[])):
        notes.append('Provisional references were excluded from the coordinate anchors.')
    eligible=~np.isin(s['stage'],['positive','negative','hold','equilibrium','rest_candidate'])
    sigma=None
    sections=[]
    if rep['selected']!='unavailable':
        w=np.asarray(rep['weights'])
        sigma=math.sqrt(float(w@report['noise']['covariance']@w))
        sections=_sections(s,s['signal'],sigma,eligible)
    results['period'],results['frequency'],results['magnetic_decay']=_combine(sections)
    results['magnetic_drop_time']=(_drop(s,report,sigma) if not sections else
            decision('s','Oscillatory sections make a single relaxation crossing ambiguous.'))
    onset=report['release_row']
    if onset is None:
        notes.append('No selected release. Stretches describe observed motion only. No onset was assigned.')
    elif any(g['start']<onset for g in sections):
        notes.append('Repeated motion precedes the selected release. Check for a late or incorrect marker.')
    if not report['stages'].get('rest_candidate'):
        notes.append('No confirmed quiet tail. Local slopes describe only the observed span.')
    s['motion_section']=np.zeros(n,dtype=int)
    s['magnetic_turn']=np.zeros(n,dtype=bool)
    for number,g in enumerate(sections,1):
        g['id']=number
        a,b=g['start'],g['stop']
        g['relative_to_release']=('unresolved' if onset is None else 'before' if b<=onset else
                                  'across' if a<onset else 'after')
        s['motion_section'][a:b]=number*s['retained'][a:b]
        s['magnetic_turn'][g['turn_rows']]=True
    mechanical=_physical(report,s,source,results)
    _viscosity(results,source,experiment)
    return dict(version=VERSION,qualified=False,limits=LIMITS,results=results,notes=notes,
                signal=rep['selected'],noise_sigma=sigma,sections=sections,mechanical_sections=mechanical,
                method='Alternating signed turns on retained rows. Separate stretches across timing breaks, '
                       'clipping, unbridged gaps and static references. No event was changed.')
