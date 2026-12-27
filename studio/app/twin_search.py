"""Search signed XYZ simulations using verified pairs from the base comparison.

The recording is never interpolated. Coarse features only bound the bank
distance. Retained matches are evaluated at every contributing device time.
"""
from functools import lru_cache
import json
import math

import numpy as np

from . import twin_bank, twin_waveform
from .m3.repository import require

VERSION='xyz-block-means-1'
BLOCK_US=125000
KEEP=4


def _support(wave,end=None):
    rows=np.asarray(wave['rows'],dtype=float)
    us=rows[:,1].astype(np.int64)-wave['release_tick_us']
    duration=int(us[-1]) if end is None else min(int(us[-1]),round(end*1e6))
    used=np.diff(us)*(rows[:-1,6]==1)*(us[1:]<=duration)
    weight=np.r_[used,0]+np.r_[0,used]
    active=weight>0
    require(duration>0 and active.sum()>=twin_waveform.MIN_PAIRS and
            used.sum()>=twin_waveform.MIN_COVERAGE*duration,
            'Not enough paired time inside this simulation window.')
    y=rows[active,7:10]
    require(np.isfinite(y).all(),'Nonfinite recorded XYZ values.')
    return us[active],weight[active],y,dict(pairs=int(active.sum()),duration_s=duration/1e6,
           covered_s=int(used.sum())/1e6,coverage=float(used.sum()/duration))


def _interpolation(t,grid):
    require(t[0]>=grid[0]-1e-12 and t[-1]<=grid[-1]+1e-12,'Simulation too short for this recording.')
    hi=np.clip(np.searchsorted(grid,t),1,len(grid)-1)
    return hi,(t-grid[hi-1])/(grid[hi]-grid[hi-1])


def _at(xyz,hi,f):
    return xyz[...,hi-1,:]*(1-f[:,None])+xyz[...,hi,:]*f[:,None]


@lru_cache(maxsize=2)
def _features(key,version,width,tick_bytes,weight_bytes):
    """Two immutable screens at most. No recording values are cached."""
    grid,_,xyz,_=twin_bank.projected(key)
    us=np.frombuffer(tick_bytes,dtype='<i8')
    weights=np.frombuffer(weight_bytes,dtype='<i8')
    groups=np.unique(us//width,return_inverse=True)[1]
    sums=np.bincount(groups,weights=weights)
    hi,f=_interpolation(us/1e6,grid)
    # Combine the linear interpolation and trapezoid operators once per mask.
    average=np.zeros((len(sums),len(grid)))
    np.add.at(average,(groups,hi-1),weights*(1-f))
    np.add.at(average,(groups,hi),weights*f)
    average/=sums[:,None]
    means=average@xyz.reshape(-1,len(grid),3)
    for a in (means,groups,sums,hi,f):
        a.setflags(write=False)
    return means,groups,sums,hi,f


def _entry(delta,weight):
    mse=np.average(delta*delta,axis=0,weights=weight)
    return dict(rms_vector=float(np.sqrt(mse.sum())),rms_xyz=np.sqrt(mse).tolist())


def _rank(bank,lower,y,weight,hi,f):
    # Jensen's inequality makes the block mean error a lower bound. Refine
    # until every remaining candidate is provably worse, retaining ties by ID.
    order=np.argsort(lower,kind='stable')
    best=[]
    count=0
    for first in range(0,len(order),16):
        indices=order[first:first+16]
        if len(best)>=KEEP and lower[indices[0]]>best[-1][0]+1e-12:
            break
        delta=_at(bank[indices],hi,f)-y
        mse=np.average(delta**2,axis=1,weights=weight)
        best.extend((float(v.sum()),int(i)) for i,v in zip(indices,mse))
        best=sorted(best)[:KEEP]
        count+=len(indices)
    return [i for _,i in best],count


def bank_search(wave,key):
    require(key[0]==twin_bank.source_key(),'The bank changed after the scenario was prepared.')
    grid,mu,xyz,info=twin_bank.projected(key)
    ids=json.loads(info)['profile_ids']
    us,weight,y,support=_support(wave,grid[-1])
    means,groups,sums,hi,f=_features(key,VERSION,BLOCK_US,us.astype('<i8').tobytes(),
                                    weight.astype('<i8').tobytes())
    target=np.zeros((len(sums),3))
    np.add.at(target,groups,weight[:,None]*y)
    target/=sums[:,None]
    lower=np.average(np.sum((means-target)**2,axis=2),axis=1,weights=sums)
    paths=xyz.reshape(-1,len(grid),3)
    winners,count=_rank(paths,lower,y,weight,hi,f)
    matches=[]
    for i in winners:
        p,j=divmod(i,len(mu))
        delta=y-_at(paths[i],hi,f)
        matches.append(dict(_entry(delta,weight),profile=ids[p],simulation_cP=float(mu[j]),
                       edge=j in (0,len(mu)-1),lower_bound=float(np.sqrt(lower[i]))))
    require(twin_bank.source_key()==key[0],'The bank changed during search.')
    return dict(status='compared',source='Verified signed mechanical bank',qualified=False,
                motion_sha256=twin_bank.WAVE_SHA,profiles_sha256=twin_bank.PROFILE_SHA,
                candidates=len(lower),refined=count,blocks=len(sums),support=support,matches=matches,
                partial=bool(wave['duration_s']>grid[-1]),times_s=grid.tolist(),
                traces=[paths[i].tolist() for i in winners])


@lru_cache(maxsize=20)
def _local_path(parameters,stokes,seconds,fs,stride,memory):
    """Keep only the time and displacement columns, independent of sensor pose."""
    from .twin import _integrate
    fine,_=_integrate(parameters,stokes,seconds,fs,stride,memory)
    coarse,_=_integrate(parameters,stokes,seconds,fs,stride//2,memory)
    path=fine[:,:2].copy()
    path.setflags(write=False)
    return path,float(np.max(abs(fine[:,1]-coarse[:,1])))


def local_search(c,model,wave,skip,nmem,update):
    """Full-length, fixed apparatus simulations around the entered viscosity."""
    from .twin import params, _project_at_times
    us,weight,y,support=_support(wave)
    times=us/1e6
    tested={}
    excluded=[]
    def test(cp):
        if cp in tested or not .1<=cp<=30000:
            return
        update('Comparing full trajectories at the selected geometry',.84+.01*len(tested))
        tested[cp]=None
        try:
            p,stokes=params(c,cp,c['law'])
            path,change=_local_path(tuple(p),stokes,c['seconds'],c['fs'],skip,nmem)
            t,x=path.T
            require(change<=.02*c['stroke_mm'],'Time-step sensitivity exceeds 2% of stroke.')
            require(np.max(abs(x))<c['available_mm'],'Travel exceeds the measured clearance.')
            obs=_project_at_times(t,x,c,model,False)
            xyz,valid=obs['normalized_xyz'],obs['sensor_valid']
            require(valid.all() and np.isfinite(xyz).all(),'A candidate exceeds the field limit.')
            delta=y-_at(xyz,*_interpolation(times,t))
            tested[cp]=(dict(_entry(delta,weight),simulation_cP=cp,step_change_mm=change),xyz,t)
        except (ValueError,FloatingPointError,OverflowError) as exc:
            excluded.append(dict(simulation_cP=cp,reason=str(exc)))
    def ranked():
        return sorted((v for v in tested.values() if v is not None),
                      key=lambda v:(v[0]['rms_vector'],v[0]['simulation_cP']))
    for factor in (1.,.9,1.1,.5,2.,.25,4.):
        test(c['cp']*factor)
    if c['compare']=='fluid':
        test(c['other_cp'])
    # Two rounds of local log-grid refinement. No extrapolation or inverse fit.
    for _ in range(2):
        choices=ranked()
        require(choices,'No stable, in-range trajectory at these settings.')
        center=choices[0][0]['simulation_cP']
        keys=sorted(tested)
        i=keys.index(center)
        for j in (i-1,i+1):
            if 0<=j<len(keys) and tested[keys[j]] is not None:
                test(math.sqrt(center*keys[j]))
    best=ranked()[:KEEP]
    keys=sorted(cp for cp,v in tested.items() if v is not None)
    require(len(keys)>=2,'Fewer than two stable simulation inputs.')
    matches=[dict(row,edge=row['simulation_cP'] in (keys[0],keys[-1])) for row,_,_ in best]
    return dict(status='compared',source='Selected apparatus and drag law',qualified=False,
                candidates=len(tested),refined=len(keys),inputs_cP=sorted(tested),excluded=excluded,
                support=support,matches=matches,partial=False,times_s=best[0][2].tolist(),
                traces=[xyz.tolist() for _,xyz,_ in best])


def compare(c,wave,model,bank_key,bank_note,skip,nmem,update):
    result=dict(version=VERSION,qualified=False,source=wave['source'],capture_sha256=wave['capture_sha256'],
                feature='Time-weighted mean normalized XYZ in 125 ms blocks from the recorded cue.',
                metric='RMS vector on adjacent usable pairs. Clean simulated XYZ interpolated to device times.',
                limitation='Simulation inputs only. A close waveform does not establish viscosity or validate calibration.')
    if wave['status']!='compared' or c['memory_limited']:
        return dict(result,status='withheld',reason=wave.get('reason') or 'Disable low-memory mode for search.')
    # The base comparison is authoritative for time support, including masked simulation knots.
    # A bank failure must never discard the independently computed base or local response.
    for name in ('bank','local'):
        try:
            if name=='bank':
                require(bank_key is not None,bank_note or 'No compatible signed paths.')
                result[name]=bank_search(wave,bank_key)
            else:
                result[name]=local_search(c,model,wave,skip,nmem,update)
        except (ValueError,OSError,FloatingPointError,OverflowError) as exc:
            result[name]=dict(status='withheld',qualified=False,reason=str(exc))
    return dict(result,status='compared' if any(result[n]['status']=='compared' for n in ('bank','local')) else 'withheld')


def summary(result):
    return {name:({k:v for k,v in value.items() if k not in ('traces','times_s')}
                  if name in ('local','bank') else value) for name,value in result.items()}
