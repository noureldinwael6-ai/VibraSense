"""Deterministic release alignment bounds for synthetic observations only."""
import numpy as np

VERSION='M8.6B-release-1'
SCOPE='Nominal simulated release only. No uncertain time shift is fitted.'


def _bounds(times,epoch,early_s,late_s):
    """Elapsed time for every assumed origin in [epoch - early, epoch + late]."""
    t=np.asarray(times,dtype=float)
    if np.max(abs(t))>=2**32:
        raise ValueError('Use relative seconds with microsecond precision for release uncertainty.')
    elapsed=t-epoch
    low,high=elapsed-late_s,elapsed+early_s
    # Account for the precision of the original time coordinate at a coincident boundary.
    tol=np.spacing(np.maximum(abs(t),abs(epoch)))+np.spacing(abs(elapsed))
    low[abs(low)<=tol]=0.
    high[abs(high)<=tol]=0.
    # A sample at the assumed release belongs to free motion, including the late endpoint.
    phase=np.where(low>=0,1,np.where(high<0,-1,0))
    return low,high,phase


def assess(t,epoch,p,obs,reference):
    """Classify attempts independently of the availability and age of the sensor signal."""
    early=p['release_early_ms']/1000
    late=p['release_late_ms']/1000
    attempts=obs['jitter']['time_s'] if 'jitter' in obs else t
    path=obs.get('conversion',obs.get('jitter',reference))
    signal=path['time_s'] if 'conversion' in obs else attempts
    valid=path['sensor_valid'] & ~np.ma.getmaskarray(signal)
    first,last,phase=_bounds(attempts,epoch,early,late)
    low,high,state=_bounds(signal,epoch,early,late)
    certain=valid & (state==1)
    possible=valid & (state>=0)
    columns=dict(release_read_min_s=first,release_read_max_s=last,release_read_phase=phase,
                 release_signal_min_s=np.ma.array(low,mask=~valid),
                 release_signal_max_s=np.ma.array(high,mask=~valid),
                 release_signal_phase=np.ma.array(state,mask=~valid),
                 release_post_valid=certain)

    def first_time(mask):
        return float(signal[np.argmax(mask)]-epoch) if mask.any() else None

    summary=dict(attempts=len(t),ambiguous_attempts=int((phase==0).sum()),usable=int(valid.sum()),
                 before=int((valid & (state==-1)).sum()),ambiguous=int((valid & (state==0)).sum()),
                 post_min=int(certain.sum()),post_max=int(possible.sum()),
                 first_possible_post_s=first_time(possible),first_certain_post_s=first_time(certain))
    return dict(epoch_s=float(epoch),columns=columns,summary=summary)


def report(p,version,base,comparison,hold):
    attempt_clock='jitter_time_s' if 'jitter_us' in p else 'time_s'
    return dict(origin='synthetic',qualified=False,reference_version=version,simulated_release_s=0.,
                earliest_s=-p['release_early_ms']/1000,latest_s=p['release_late_ms']/1000,
                assumption='One shared alignment interval. No probability distribution or operator mark.',
                phases='-1 before every assumed release, 0 ambiguous, 1 at or after every assumed release.',
                attempt_clock=attempt_clock,signal_clock='conversion_time_s' if 'conversion_hz' in p else attempt_clock,
                early_context_complete=bool(hold is not None or p['release_early_ms']==0),
                bank_scope=SCOPE,base=base,comparison=comparison,pre_release=hold)
