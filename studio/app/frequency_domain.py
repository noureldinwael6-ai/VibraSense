"""Local Hann spectra and magnetic amplitude checks on original, retained observations."""
import math

import numpy as np

from . import recovery, selection
from .preprocessing import PARAMETERS


VERSION = 'M8.5B-frequency-1'
LIMITS = dict(max_rows=selection.MAX_ROWS,min_rows=96,max_jitter=selection.LIMITS['max_jitter'],
              max_clock_error_ticks=selection.LIMITS['max_clock_error_ticks'],
              min_samples_per_cycle=selection.LIMITS['min_samples_per_cycle'],
              max_difference=selection.LIMITS['max_disagreement'],min_power_fraction=.45,
              grid_factor=8,competitor_power=.25,min_fall=recovery.LIMITS['min_fall'],
              max_loss_spread=recovery.LIMITS['max_decay_spread'])


def _power(y):
    # Padding samples the window response more finely. It cannot improve resolution.
    w = np.hanning(len(y))
    return abs(np.fft.rfft(w*(y-np.average(y,weights=w)),LIMITS['grid_factor']*len(y)))**2


def _width(power, peak, step):
    """Interpolate the nearest half-power crossings on either side of a local maximum."""
    level = power[peak]/2
    left = np.flatnonzero(power[:peak]<level)
    right = np.flatnonzero(power[peak+1:]<level)
    if not len(left) or not len(right):
        return None
    i,j = left[-1],peak+1+right[0]
    a = i+(level-power[i])/(power[i+1]-power[i])
    b = j-(level-power[j])/(power[j-1]-power[j])
    return dict(low_hz=a*step,high_hz=b*step,width_hz=(b-a)*step)


def _project(t, y, f, rate=0.):
    """Hann-weighted sinusoidal components and offset on the actual clock."""
    angle = (2*math.pi*f)*t
    basis = np.column_stack((np.cos(angle),np.sin(angle),np.ones(len(t))))
    if rate:
        basis[:,:2] *= np.exp(-rate*t[:,None])
    root = np.sqrt(np.maximum(0.,np.hanning(len(t))))
    coefs,_,rank,_ = np.linalg.lstsq(root[:,None]*basis,root*y,rcond=None)
    if rank!=3 or not np.isfinite(coefs).all():
        raise ValueError('Unresolved sinusoid.')
    return coefs,basis@coefs


def _loss(t,y,noise,run,envelope):
    """Compare equal-length tapered amplitudes, independently of peak width."""
    n = len(t)//2
    out = dict(status='withheld',halves=[])
    f = run['frequency_hz']
    for first in (0,len(t)-n):
        last = first+n
        coeff,_ = _project(t[first:last],y[first:last],f)
        center = np.average(t[first:last],weights=np.hanning(n))
        out['halves'].append(dict(start=run['start']+first,stop=run['start']+last,
                                  center_s=center,amplitude=math.hypot(*coeff[:2])))
    early,late = out['halves']
    a,b = early['amplitude'],late['amplitude']
    elapsed = late['center_s']-early['center_s']
    out['center_spacing_s'] = elapsed
    if min(a,b)<4*noise:
        return dict(out,reason='Each half needs a tone amplitude of at least four noise scales.')
    if b>(1-LIMITS['min_fall'])*a or a-b<=2*noise:
        return dict(out,reason='Growth or insufficient loss between the two halves.')
    rate = math.log(a/b)/elapsed
    bounds = [math.log((a-u)/(b+u))/elapsed for u in (noise,-noise)]
    coefs,prediction = _project(t,y,f,rate)
    residual = y-prediction
    span = float(np.ptp(y))
    rms = float(np.sqrt(np.mean(residual**2)))
    out.update(convergence='direct',residual_rms_fraction=rms/span,
               residual_limit=min(.18,max(.025,2*noise/span)))
    if rms/span>out['residual_limit']:
        return dict(out,reason='A single decaying tone leaves large residuals on the observed rows.')
    out.update(rate_per_s=rate,sensitivity_per_s=bounds,cosine=coefs[0],sine=coefs[1],offset=coefs[2])
    if envelope and envelope.get('rate_per_s') and (envelope['start'],envelope['stop'])==(run['start'],run['stop']):
        other = envelope['rate_per_s']
        out['envelope_per_s'] = other
        if envelope['status']=='conflict' or abs(rate-other)>LIMITS['max_loss_spread']*(rate+other)/2:
            return dict(out,status='conflict',reason='Magnetic envelope and spectral loss checks disagree.')
    return dict(out,status='diagnostic',reason='Magnetic amplitude loss between window centers only.')


def _run(report,s,noise,index,a,b):
    timing = report['turn_timing']
    choice = report['selection']
    local = timing['runs'][index] if index is not None else None
    out = dict(status='withheld',timing_run=index,start=a,stop=b,observations=b-a,stage=str(s['stage'][a]))
    ticks = s['tick_us'][a:b]
    out.update(first_tick_us=int(ticks[0]),last_tick_us=int(ticks[-1]),
               elapsed_s=(int(ticks[-1])-int(ticks[0]))*1e-6)
    if b-a<LIMITS['min_rows'] or b-a>LIMITS['max_rows']:
        return dict(out,reason='Need 96 to 4,096 consecutive observations on the comparison interval.')
    y = s['quadratic' if choice['coordinate']=='quadratic' else 'signal'][a:b]
    dt = np.diff(ticks)
    if (not s['retained'][a:b].all() or s['reconstructed'][a:b].any() or not s['reliable'][a:b].all()
            or not np.isfinite(y).all() or np.ptp(s['segment'][a:b]) or out['stage'] not in selection.MOTION
            or np.any(s['stage'][a:b]!=out['stage']) or np.any(dt<PARAMETERS['min_tick_us'])
            or np.any(dt>PARAMETERS['max_tick_us'])):
        return dict(out,reason='Need one continuous stage without repairs, clock breaks or unsupported rows.')
    t = (ticks-ticks[0])*1e-6
    clock = selection._clock(t)
    step = clock['mean_tick_s']
    out.update(clock=clock,sample_hz=1/step,nyquist_hz=.5/step,resolution_hz=1/(len(y)*step),
               max_supported_hz=1/(LIMITS['min_samples_per_cycle']*clock['max_tick_s']))
    if not clock['regular']:
        return dict(out,reason='Clock jitter or cumulative timing error is too large for a uniform FFT.')
    if np.std(y)<2*noise:
        return dict(out,reason='Variation does not resolve twice the projected noise.')
    prior = next((c for c in choice['candidates'] if c['method']=='Split spectrum'
                  and 'frequency_hz' in c and (a,b)==(choice.get('start'),choice.get('stop'))),None)
    check = prior or selection._spectrum(t,y,noise,clock)
    out['reused_split'] = prior is not None
    if 'frequency_hz' in check:
        for key in ('half_peaks_hz','min_power_fraction','sensitivity_hz'):
            out[key] = check[key]

    power = _power(y)
    factor = LIMITS['grid_factor']
    grid = out['resolution_hz']/factor
    native = power[::factor]
    if not np.isfinite(power).all() or native[1:].sum()<=0:
        return dict(out,reason='No resolved power after windowing and mean removal.')
    out['power_fraction'] = (native[1:]/native[1:].sum()).tolist()
    peak = int(np.argmax(power[1:]))+1
    maxima = np.flatnonzero((power[1:-1]>=power[:-2]) & (power[1:-1]>power[2:]))+1
    if power[-1]>power[-2]:
        maxima = np.append(maxima,len(power)-1)
    rivals = maxima[abs(maxima-peak)>=2*factor]
    if len(rivals):
        rival = rivals[np.argmax(power[rivals])]
        if power[rival]>=LIMITS['competitor_power']*power[peak]:
            return dict(out,status='conflict',peak_hz=peak*grid,competitor_hz=rival*grid,
                        relative_power=power[rival]/power[peak],
                        reason='Two separated peaks compete. No single frequency or loss rate.')
    if check['status'] not in ('supported','selected'):
        if ('half_peaks_hz' in check and
                np.ptp([check['frequency_hz'],*check['half_peaks_hz']])>LIMITS['max_difference']*check['frequency_hz']):
            out['status'] = 'conflict'
        return dict(out,reason=check['reason'])
    if not local and choice['regime']=='conflicting':
        return dict(out,status='conflict',reason='A broad spectrum cannot override incompatible local timing.')
    if any(np.std(block)<2*noise for block in np.array_split(y,2)):
        return dict(out,reason='One half lacks enough variation above noise.')
    f = check['frequency_hz']
    out.update(frequency_hz=f,observed_band=_width(power,peak,grid))
    if local:
        out.update(turn_hz=local['peaks']['frequency_hz'],crossing_hz=local['zero']['frequency_hz'])
        if local['status']=='conflict' or any(abs(f/ref-1)>LIMITS['max_difference']
                                             for ref in (out['turn_hz'],out['crossing_hz'])):
            return dict(out,status='conflict',reason='Spectrum and local timing disagree. Keep each estimate separate.')
    try:
        _,steady = _project(t,y,f)
        template = _power(steady)
        out['steady_band'] = _width(template,int(np.argmax(template[1:]))+1,grid)
        left = max(0,peak-3*factor)
        band = slice(left,peak+3*factor+1)
        out['profile'] = dict(start_hz=left*grid,step_hz=grid,
                              observed=(power[band]/power[peak]).tolist(),
                              steady=(template[band]/template.max()).tolist())
        if local:
            out['loss'] = _loss(t,y,noise,out,report['robust_envelope']['runs'][index])
        else:
            out['loss'] = dict(status='withheld',reason='No matched signed turn and crossing interval for loss.')
    except (ValueError,np.linalg.LinAlgError,FloatingPointError):
        return dict(out,reason='The sinusoidal projections could not be resolved.')
    return dict(out,status='diagnostic',reason='Peak repeated in both halves. '+(
        'Local timing agrees.' if local else 'No simultaneous signed timing comparison.'))


def compare(report, series):
    """Match original turn endpoints. Keep the selector's fallback independent of shorter spans."""
    timing,choice = report['turn_timing'],report['selection']
    out = dict(version=VERSION,qualified=False,simulated=timing['simulated'],coordinate=choice['coordinate'],
               window='Hann',split_support=timing['split_support'],status='withheld',
               limits=LIMITS.copy(),runs=[],run_count=0)
    if choice['regime']=='nonoscillating':
        return dict(out,reason='A referenced fall does not establish repeated motion.')
    noise = timing.get('noise_sigma',choice.get('noise_sigma'))
    if noise is None and choice['coordinate']!='quadratic':
        noise = report['recovery']['noise_sigma']
    if noise is None or not np.isfinite(noise) or noise<=0:
        return dict(out,reason='No supported motion interval with resolved magnetic noise.')
    out['noise_sigma'] = noise
    runs = out['runs']
    for i,span in enumerate(timing['runs']):
        if 'zero' in span:
            runs.append(_run(report,series,noise,i,span['start'],span['stop']))
    if not any('frequency_hz' in g or g['status']=='conflict' for g in runs):
        fallback = (choice['start'],choice['stop']) if 'start' in choice else None
        if not fallback and choice['regime']=='conflicting':
            # The selector can stop before picking rows when turns disagree.
            # Expose competing peaks without promoting a single frequency.
            y = series['quadratic' if choice['coordinate']=='quadratic' else 'signal']
            mask = (series['retained'] & series['reliable'] & ~series['reconstructed']
                    & np.isin(series['stage'],selection.MOTION) & np.isfinite(y))
            fallback = selection._range(series,mask,y)
        if fallback and not any((g['start'],g['stop'])==fallback for g in runs):
            runs.append(_run(report,series,noise,None,*fallback))
    out['run_count'] = len(runs)
    values = [g['frequency_hz'] for g in runs if g['status']=='diagnostic']
    rates = [g['loss']['rate_per_s'] for g in runs if 'rate_per_s' in g.get('loss',{})]
    if len(rates)>1 and np.ptp(rates)>LIMITS['max_loss_spread']*np.median(rates):
        return dict(out,status='conflict',reason='Magnetic loss rates differ across stretches. Keep them separate.')
    if (choice['regime']=='conflicting' or timing['status']=='conflict'
            or any(g['status']=='conflict' or g.get('loss',{}).get('status')=='conflict' for g in runs)
            or len(values)>1 and np.ptp(values)>LIMITS['max_difference']*np.median(values)):
        return dict(out,status='conflict',reason='Keep the conflicting local results separate.')
    if not values:
        return dict(out,reason='No repeatable spectral frequency on the supported intervals.')
    return dict(out,status='diagnostic',reason='Local magnetic frequency only. No averaging across stretches.')


def preview(result):
    return dict(result,runs=[{k:v for k,v in g.items() if k!='power_fraction'}
                             for g in result['runs'][:12]])
