"""One buffered replay against the base simulation, in relative sensor XYZ."""
import numpy as np

from .m3 import repository, ruler
from .twin_timing import BREAK_US

VERSION='M8.6B-waveform-1'
MIN_PAIRS=50
MIN_COVERAGE=.8
COLUMNS=['index','recorded_us','elapsed_s','observed_valid','simulation_valid','paired','to_next_used',
         *(f'{group}_{axis}_normalized' for group in ('observed','base','residual') for axis in 'xyz')]


def _incompatible(c,capture,trial,hashes,screen):
    m=capture.meta
    if capture.origin=='recorded export':
        return 'Archived counts lack rest and hold vectors, verified freshness and a release cue. Replay only.'
    if trial is None or capture.origin not in ('physical','demo'):
        return 'Select a saved buffered trial with an observed release cue.'
    if trial['analysis'].get('input_sha256')!=hashes:
        return 'The original input checksums are missing or differ. Preserve and check the saved trial.'
    if (m.get('reason')!='COMPLETE' or m.get('operator_cancelled') or m.get('unbound') or
            capture.reason or trial['features'].get('fatal')):
        return 'Use a complete trial that passed its original quality checks.'
    if type(m.get('onset')) is not int or not 0<=m['onset']<len(capture.ticks):
        return 'No recorded release cue. The first recorded tick cannot substitute for release.'
    if any(row[0]!=i for i,row in enumerate(capture.ticks)):
        return 'The recorded sequence is incomplete or out of order.'
    if m.get('eq') is None or m.get('held') is None:
        return 'Both recorded rest and positive hold XYZ references are required.'
    if np.max(np.abs(np.asarray([m['eq'],m['held']],float)))>=18000:
        return 'A recorded reference exceeds the replay model range.'
    if capture.origin=='physical':
        from .science import _apparatus_signature
        if not trial['accepted'] or trial['analysis'].get('automated_quality_passed') is not True:
            return 'The physical trial must pass automated and operator review.'
        if not c['setup'] or c['setup']!=m['apparatus']:
            return 'Select the same measured apparatus as the recording.'
        rig=repository.setup(c['setup'])
        if 'placement' not in rig:
            return 'This legacy setup has no measured sensor placement.'
        condition=m.get('condition')
        if (not isinstance(condition,dict) or condition.get('source')!='physical' or
                condition.get('apparatus')!=_apparatus_signature(c['setup']) or
                condition.get('firmware')!=rig['firmware']):
            return 'The recorded apparatus, source or firmware does not match the measured setup.'
        settings=m.get('magnetometer')
        try:
            ruler.check_sensor(rig,settings if isinstance(settings,dict) else None)
        except ValueError:
            return 'Check sensor readback, range and conversion rate against the measured setup.'
        if capture.temperature is None or abs(capture.temperature-c['temperature'])>rig['temperature_u_C']+1e-9:
            return ('No measured trial temperature is available.' if capture.temperature is None else
                    f'Match the trial temperature of {capture.temperature:g} °C within the setup uncertainty.')
    else:
        if trial['analysis'].get('practice_passed') is not True:
            return 'Choose a practice trial that passed the demo checks.'
        if m['apparatus']!=(c['setup'] or 'prototype-1'):
            return 'Use the same practice apparatus as the demo trial.'
    stroke=m.get('stretch_mm')
    if type(stroke) not in (int,float) or stroke<=0:
        return 'A measured positive hold distance is required. A planned stroke is insufficient.'
    if abs(stroke-c['stroke_mm'])>.001:
        return f'Match the recorded positive hold distance of {stroke:g} mm.'
    uncertainty=m.get('density_uncertainty') or 0.
    if type(uncertainty) not in (int,float) or uncertainty<0 or capture.density is None:
        return 'Check the recorded density and uncertainty.'
    if abs(capture.density-c['rho'])>uncertainty+1e-9:
        return f'Match the recorded density of {capture.density:g} kg/m³ within its stated uncertainty.'
    if any(k in c['magnetic'] for k in ('conversion_hz','jitter_us','orientation_hz','lateral_hz','release_early_ms')):
        return 'Use the fixed base pose and clock. Turn off rotation, lateral motion, jitter, conversions and release bounds.'
    if not screen['chord_supported']:
        return screen['reason'] or 'Choose a pose with a distinguishable rest-to-hold signal.'
    return None


def _sample(times,obs):
    """Interpolate only between adjacent valid simulation points. Exact knots stand alone."""
    grid=obs['time_s']
    xyz=obs['normalized_xyz']
    right=np.searchsorted(grid,times).clip(max=len(grid)-1)
    left=(right-1).clip(min=0)
    at_left=np.abs(times-grid[left])<=1e-12
    at_right=np.abs(times-grid[right])<=1e-12
    right=np.where(at_left,left,right)
    left=np.where(at_right,right,left)
    width=grid[right]-grid[left]
    f=np.divide(times-grid[left],width,out=np.zeros_like(times),where=width>0)
    values=xyz[left]+f[:,None]*(xyz[right]-xyz[left])
    valid=(obs['sensor_valid'][left] & obs['sensor_valid'][right] &
           (times>=grid[0]-1e-12) & (times<=grid[-1]+1e-12))
    return values,valid


def compare(c,capture,trial,hashes,replay,obs,screen):
    """Report only comparable full releases. Keep evidence and predictions separate."""
    result=dict(version=VERSION,status='withheld',qualified=False,source=capture.origin,
                recording=capture.name,capture_sha256=capture.digest,input_sha256=hashes,
                simulation='base',alignment='Recorded onset cue against simulated zero, no fitted shift.',
                units='Dimensionless XYZ, each relative to its own rest-to-hold vector length.',
                min_pairs=MIN_PAIRS,min_coverage=MIN_COVERAGE,max_interval_us=BREAK_US)
    reason=_incompatible(c,capture,trial,hashes,screen)
    if reason:
        return dict(result,reason=reason)
    m=capture.meta
    cue=m['onset']
    result['recorded_context']=dict(apparatus=m['apparatus'],stroke_mm=m['stretch_mm'],
                                    density_kg_m3=capture.density,temperature_C=capture.temperature)
    us=np.asarray(capture.ticks,dtype=np.int64)[cue:,1]
    recorded=np.asarray(replay['rows'][cue:],float)
    times=recorded[:,0]
    result.update(release_index=cue,release_tick_us=int(us[0]),duration_s=float(times[-1]),
                  samples=len(times),simulation_s=float(obs['time_s'][-1]))
    if times[-1]>obs['time_s'][-1]+1e-12:
        return dict(result,reason=f'Increase simulation duration to cover all {times[-1]:.6f} s after the cue.')
    values,valid=_sample(times,obs)
    observed=recorded[:,4].astype(bool)
    paired=observed & valid
    dt=np.diff(us)
    # A faster model can have a masked knot strictly between two valid reads.
    missing=obs['time_s'][~obs['sensor_valid']]
    crossed=np.diff(np.searchsorted(missing,times))>0
    intervals=paired[:-1] & paired[1:] & (dt<=BREAK_US)
    result['intervening_gaps']=int((intervals & crossed).sum())
    intervals &= ~crossed
    # Each contiguous pair contributes half its interval to each endpoint.
    used=dt*intervals
    weights=(np.r_[used,0]+np.r_[0,used])/2
    total=int(us[-1]-us[0])
    covered=int(used.sum())
    result.update(paired=int(paired.sum()),invalid_recorded=int((~observed).sum()),
                  invalid_simulated=int((~valid).sum()),time_breaks=int((dt>BREAK_US).sum()),
                  contributing=int((weights>0).sum()),covered_s=covered/1e6,
                  coverage=covered/total if total else 0.)
    if result['contributing']<MIN_PAIRS or result['coverage']<MIN_COVERAGE:
        return dict(result,reason=f'Need at least {MIN_PAIRS} contributing pairs and {MIN_COVERAGE:.0%} elapsed coverage. Check masks and timing gaps.')
    delta=recorded[:,1:4]-values
    rms=np.sqrt(np.average(delta**2,axis=0,weights=weights))
    rows=[]
    for i,t in enumerate(times):
        rows.append([cue+i,int(us[i]),float(t),int(observed[i]),int(valid[i]),int(paired[i]),
                     int(i<len(intervals) and intervals[i]),
                     *(recorded[i,1:4].tolist() if observed[i] else [None]*3),
                     *(values[i].tolist() if valid[i] else [None]*3),
                     *(delta[i].tolist() if paired[i] else [None]*3)])
    return dict(result,status='compared',reason=None,rms_xyz=rms.tolist(),rms_vector=float(np.linalg.norm(rms)),
                metric='Recorded minus base XYZ. Time-weighted RMS vector length over adjacent usable pairs.',
                rows=rows)
