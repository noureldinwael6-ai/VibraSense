"""Winding of observed magnetic axis pairs around the measured equilibrium."""
from collections import Counter
import math

import numpy as np

from . import selection
from .preprocessing import PARAMETERS


VERSION = 'M8.5B-winding-1'
LIMITS = dict(max_rows=selection.MAX_ROWS,max_windows=512,min_windows=5,min_spacings=12,
              clearance_scales=4.,max_step_deg=90.,max_closure_deg=45.,max_plot_rows=128)
PLANES = ('XY','XZ','YZ')


def _polygon(points):
    """The final edge closes the polygon. It is never an extra observation."""
    end = np.roll(points,-1,axis=0)
    delta = end-points
    length2 = np.sum(delta*delta,axis=1)
    fraction = np.divide(-np.sum(points*delta,axis=1),length2,
                         out=np.zeros_like(length2),where=length2>0)
    nearest = points+np.clip(fraction,0,1)[:,None]*delta
    clearance = float(np.sqrt(np.min(np.sum(nearest**2,axis=1))))
    out = dict(clearance_scales=clearance)
    if clearance<=LIMITS['clearance_scales']:
        return dict(out,reason='near equilibrium')
    cross = points[:,0]*end[:,1]-points[:,1]*end[:,0]
    angles = np.arctan2(cross,np.sum(points*end,axis=1))
    out.update(max_step_deg=float(np.degrees(abs(angles[:-1])).max()),
               closure_deg=float(np.degrees(abs(angles[-1]))))
    if out['closure_deg']>LIMITS['max_closure_deg']:
        return dict(out,reason='wide closing angle')
    if out['max_step_deg']>LIMITS['max_step_deg']:
        return dict(out,reason='large angular step')
    turns = float(angles.sum()/(2*math.pi))
    if abs(turns-round(turns))>1.e-8:
        return dict(out,reason='unresolved angle sum')
    return dict(out,winding=round(turns))


def _cycle(xy, a, b):
    check = _polygon(xy)
    out = dict(start=a,stop=b,full=check)
    if 'winding' not in check:
        return dict(out,reason=check['reason'])
    # Keep both observed turns even when the span has an odd number of steps.
    alternate = _polygon(xy[np.r_[np.arange(0,len(xy)-1,2),len(xy)-1]])
    out['alternate'] = alternate
    if 'winding' not in alternate:
        return dict(out,reason='alternate rows '+alternate['reason'])
    if check['winding']!=alternate['winding']:
        return dict(out,reason='winding changes on alternate rows')
    return dict(out,winding=check['winding'])


def _plane(name, xy, scale, turns):
    origin = turns[0]
    cycles = []
    longest = streak = first = 0
    for i,(a,last) in enumerate(zip(turns,turns[2:])):
        b = last+1
        item = _cycle(xy[a-origin:b-origin]/scale,a,b)
        cycles.append(item)
        streak = streak+1 if 'winding' in item else 0
        if streak>longest:
            longest,first = streak,i+1-streak
    resolved = [g['winding'] for g in cycles if 'winding' in g]
    out = dict(plane=name,scale_counts=scale,status='withheld',cycles=cycles,resolved=len(resolved),
               longest_streak=longest)
    issues = Counter(g['reason'] for g in cycles if 'reason' in g)
    if issues:
        out['common_issue'] = issues.most_common(1)[0][0]
    if len(set(resolved))>1:
        return dict(out,status='conflict',reason='Resolved cycles have different winding numbers.')
    if longest<LIMITS['min_windows']:
        return dict(out,reason='Need five consecutive overlapping cycles passing both grid checks.')
    # The first, third and fifth windows cover three full cycles without sharing interiors.
    start,stop = cycles[first]['start'],cycles[first+longest-1]['stop']
    margin = min(min(g['full']['clearance_scales'],g['alternate']['clearance_scales'])
                 for g in cycles[first:first+longest])
    out.update(status='diagnostic',winding=resolved[0],support_start=start,support_stop=stop,
               min_clearance_scales=margin,reason='Consistent on observed and alternate rows.')
    end = cycles[first]['stop']
    if end-start<=LIMITS['max_plot_rows']:
        out['example'] = dict(start=start,stop=end,counts=xy[start-origin:end-origin].tolist())
    return out


def _run(index, timing, series, eq, sd, release, spectrum, envelope, budget):
    a,b = timing['start'],timing['stop']
    out = dict(timing_run=index,start=a,stop=b,status='withheld',planes=[],windows=0)
    if timing['status']!='consistent':
        return dict(out,status=timing['status'],reason=timing['reason'])
    if a<release or timing['stage']!='post_release':
        return dict(out,reason='Only a continuous post-release stretch can support this comparison.')
    turns = timing['turn_rows']
    if len(turns)<LIMITS['min_windows']+2:
        return dict(out,reason='Need at least seven turns for three full cycles.')
    if b-a>LIMITS['max_rows'] or len(turns)-2>budget:
        return dict(out,reason='The stretch exceeds the bounded winding comparison budget.')
    ticks = series['tick_us'][a:b]
    dt = np.diff(ticks)
    xyz = np.column_stack([series['clean_'+axis][a:b] for axis in 'xyz'])-eq
    if (not series['retained'][a:b].all() or not series['observed'][a:b].all()
            or series['reconstructed'][a:b].any() or not series['reliable'][a:b].all()
            or np.any(series['stage'][a:b]!='post_release') or np.ptp(series['segment'][a:b])
            or not np.isfinite(xyz).all() or dt.min()<PARAMETERS['min_tick_us']
            or dt.max()>PARAMETERS['max_tick_us']):
        return dict(out,reason='Need original XYZ samples with no repairs, gaps or stage breaks.')
    times = series['tick_us'][turns]
    if np.min(times[2:]-times[:-2])<LIMITS['min_spacings']*dt.max():
        return dict(out,reason='Need at least twelve maximum sample spacings per cycle.')
    out.update(first_tick_us=int(ticks[0]),last_tick_us=int(ticks[-1]),observations=b-a,
               peak_hz=timing['peaks']['frequency_hz'],crossing_hz=timing['zero']['frequency_hz'])
    for key,item,value in [('spectrum',spectrum,'frequency_hz'),('envelope',envelope,'rate_per_s')]:
        if not item or (item['start'],item['stop'])!=(a,b):
            out[key] = dict(status='unmatched')
        elif item['status']=='diagnostic':
            out[key] = dict(status='diagnostic',**{value:item[value]})
        else:
            out[key] = dict(status=item['status'],reason=item['reason'])
    if any(out[k]['status']=='conflict' for k in ('spectrum','envelope')):
        return dict(out,status='conflict',reason='Conflicting scalar evidence on these rows. Keep the checks separate.')
    out['windows'] = len(turns)-2
    for name,(i,j) in zip(PLANES,((0,1),(0,2),(1,2))):
        out['planes'].append(_plane(name,xyz[:,[i,j]],float(max(sd[i],sd[j])),turns))
    if any(p['status']=='conflict' for p in out['planes']):
        return dict(out,status='conflict',reason='Winding changes within this stretch. Inspect the individual planes.')
    if not any(p['status']=='diagnostic' for p in out['planes']):
        return dict(out,reason='No plane resolves a repeatable path around equilibrium on both grids.')
    return dict(out,status='diagnostic',reason='Read each projection separately. The directions depend on sensor axes.')


def compare(report, series):
    timing = report['turn_timing']
    release = report['release_row']
    out = dict(version=VERSION,limits=LIMITS.copy(),qualified=False,status='withheld',runs=[],run_count=0,
               coordinate=timing['coordinate'],simulated=timing['simulated'],release_row=release,
               split_support=timing['split_support'],method='Planar winding about measured magnetic equilibrium',
               orientation='First axis right, second up. Positive is counterclockwise.')
    eq = report['references']['equilibrium']
    if eq is None or report['references']['hold'] is None or timing['coordinate'] not in ('weighted','quadratic'):
        return dict(out,reason='Need measured equilibrium and hold references for signed timing.')
    if release is None:
        return dict(out,reason='Need a recorded release to identify post-release cycles.')
    sd = np.asarray(report['noise']['sd_counts'])
    if sd.shape!=(3,) or not np.isfinite(sd).all() or np.any(sd<=0):
        return dict(out,reason='Need a resolved noise scale for each sensor axis.')
    if not timing['runs']:
        return dict(out,reason=timing['reason'])
    spectra = {g['timing_run']:g for g in report['frequency_domain']['runs']}
    envelopes = {g['timing_run']:g for g in report['robust_envelope']['runs']}
    budget = LIMITS['max_windows']
    for i,g in enumerate(timing['runs']):
        run = _run(i,g,series,eq,sd,release,spectra.get(i),envelopes.get(i),budget)
        out['runs'].append(run)
        budget -= run['windows']
    runs = out['runs']
    out['run_count'] = len(runs)
    values = {key:{p['winding'] for g in runs for p in g['planes'] if p['plane']==key and 'winding' in p}
              for key in PLANES}
    if (any(report[k]['status']=='conflict' for k in ('turn_timing','frequency_domain','robust_envelope'))
            or any(g['status']=='conflict' for g in runs) or any(len(v)>1 for v in values.values())):
        return dict(out,status='conflict',reason='Timing, spectral, decay or winding evidence conflicts. Keep local results separate.')
    if not any(values.values()):
        return dict(out,reason='No repeatable magnetic winding estimate. See the local checks.')
    return dict(out,status='diagnostic',reason='Projected magnetic path only. No physical motion or viscosity inference.')


def preview(result):
    runs = []
    for g in result['runs'][:12]:
        planes = [{k:v for k,v in p.items() if k!='cycles'} for p in g['planes']]
        runs.append(dict(g,planes=planes))
    return dict(result,runs=runs)
