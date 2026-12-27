"""Bounded synthetic acquisition times, isolated from the sensor fault RNG."""
import numpy as np

VERSION='M8.6B-jitter-1'
BREAK_US=15000  # Same interval test as release_analysis._segments, independent of freshness.


def acquisition_clock(t,seed,bound,*,hold=False):
    """Shift interior attempts only. The hold's next sample is the fixed release at zero."""
    nominal=np.append(t,0.) if hold else t
    if len(nominal)<3:
        raise ValueError('Timing jitter needs an interior sample between the fixed endpoints.')
    # Bound the floating-point step to less than half a microsecond.
    if np.max(np.abs(nominal))>=2**32:
        raise ValueError('Use a relative clock with microsecond precision for timing jitter.')
    intervals=np.diff(nominal)
    if np.min(intervals)*1e6<=2*bound+1e-6:
        raise ValueError('Timing jitter must be below half the shortest supplied interval.')
    rng=np.random.Generator(np.random.PCG64([seed,3 if hold else 2]))
    offsets=np.zeros(len(nominal),dtype=np.int64)
    offsets[1:-1]=rng.integers(-bound,bound+1,len(nominal)-2)
    actual=nominal+offsets/1e6
    # Remove floating arithmetic residue at the 15 ms boundary. Never sort or repair times.
    dt=np.round(np.diff(actual)*1e6,6)
    if np.any(dt<=0):
        raise ValueError('Timing jitter produced non-increasing sample times.')
    # Forward interval. The very last free sample has no successor.
    to_next=np.ma.array(np.zeros(len(t)),mask=True)
    to_next[:len(dt)]=dt
    return dict(time_s=actual[:len(t)],offset_us=offsets[:len(t)],
                to_next_us=to_next,over_15ms=to_next>BREAK_US)


def statistics(path):
    dt=path['to_next_us'].compressed()
    return dict(intervals=len(dt),min_interval_us=float(dt.min()),max_interval_us=float(dt.max()),
                over_15ms=int((dt>BREAK_US).sum()),peak_offset_us=int(np.max(abs(path['offset_us']))))
