"""Synthetic conversion readiness at recorded attempt times. No acquisition I/O."""
import numpy as np

VERSION='M8.6B-conversions-1'
BANK_REASON=('The bank assumes a regular observation grid. Conversion times and missing readings '
             'are not supported. Set the conversion rate to zero for a nominal comparison.')


def schedule(attempts,rate,loss_pct,seed,gap,*,hold=False):
    """Keep the latest successful completion since the preceding attempt, never an old value."""
    if np.max(np.abs(attempts))>=2**32:
        raise ValueError('Use relative seconds for the conversion clock.')
    elapsed=attempts-attempts[0]
    # A coincident completion belongs to this attempt. Subtracting a large epoch
    # loses precision at the scale of the original timestamps, not just elapsed time.
    slots=elapsed*rate
    precision=np.spacing(np.maximum(abs(attempts),abs(attempts[0])))*rate
    latest=np.floor(slots+precision+2*np.spacing(slots)).astype(np.int64)
    due=np.diff(latest,prepend=-1)
    # In each disjoint window, count failures backwards from the newest slot.
    # A truncated geometric draw is equivalent to testing independent slots until one succeeds.
    if loss_pct==100:
        failed=due
    elif loss_pct/100==0:
        failed=np.zeros_like(due)
    else:
        rng=np.random.Generator(np.random.PCG64([seed,5 if hold else 4]))
        failures=np.log1p(-rng.random(len(attempts)))/np.log(loss_pct/100)
        failed=np.minimum(due,failures).astype(np.int64)
    missing=np.zeros(len(attempts),dtype=bool)
    missing[gap]=True
    fresh=(failed<due)&~missing
    # Internal evaluation points for absent cells are discarded before output or comparison.
    time=attempts.copy()
    time[fresh]=np.minimum(attempts[fresh],attempts[0]+(latest[fresh]-failed[fresh])/rate)
    return dict(due=due,gap=missing,stale=(due==0)&~missing,
                unavailable=(due>0)&(failed==due)&~missing,fresh_xyz=fresh,
                time_s=np.ma.array(time,mask=~fresh),
                age_us=np.ma.array((attempts-time)*1e6,mask=~fresh))


def mask_readings(path):
    """Freshness is independent of range. Blank every unavailable observed cell."""
    fresh=path['fresh_xyz']
    path['sensor_valid'] &= fresh
    for key in ('x_mm','normalized_xyz','nominal_xyz_ut','drift_xyz','drift_in_range'):
        values=path.get(key)
        if values is not None:
            mask=~fresh if values.ndim==1 else np.broadcast_to(~fresh[:,None],values.shape)
            path[key]=np.ma.array(values,mask=mask)


def summary(path,reference):
    fresh=path['fresh_xyz']
    valid=path['sensor_valid']
    paired=valid & reference['sensor_valid']
    delta=path['normalized_xyz'].data[paired]-reference['normalized_xyz'][paired]
    times=path['time_s'].compressed()
    return dict(attempts=len(fresh),fresh=int(fresh.sum()),valid=int(valid.sum()),
                stale=int(path['stale'].sum()),unavailable=int(path['unavailable'].sum()),
                gaps=int(path['gap'].sum()),multiple_due=int((path['due']>1).sum()),
                longest_fresh_interval_s=float(np.diff(times).max()) if len(times)>1 else None,
                paired_samples=len(delta),
                peak_delta_normalized=float(np.linalg.norm(delta,axis=1).max()) if len(delta) else None,
                clipping=path.get('clip_summary'))
