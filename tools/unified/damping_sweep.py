"""Offline, independently generated free returns. No hidden values enter analyze."""
from pathlib import Path
import csv
import sys
import time

import numpy as np
from scipy.linalg import expm

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'studio'))
from app.bench.unified import damping, mechanics

RATIOS=(0,.001,.01,.05,.1,.25,.5,.75,.9,.95,.99,.999,1.,1.001,1.01,1.05,1.1,1.5,2.,5.,10.,20.,50.,100.)


def group(z):
    if not z:
        return 'undamped'
    if z<.02:
        return 'light'
    if z<.995:
        return 'under'
    if z<=1.005:
        return 'near'
    return 'over' if z<5 else 'strong'


def generate(z,case,index):
    rng=np.random.default_rng(100500+index)
    dirty=case=='disturbed'
    fs=([60,90,100,125][index%4] if dirty else 100 if case=='nominal' else 500)
    w=8.7 if not dirty else rng.uniform(7.7,10.4)
    duration=(65 if z>=20 else 20) if not dirty else rng.uniform(8,36)
    t=np.arange(0,duration,1/fs)
    amp=rng.uniform(.008,.034) if dirty else .02
    v=rng.uniform(-.003,.003) if dirty else 0.
    # Exact sampled state transition independent of the fitted basis functions.
    step=expm(np.array([[0.,1.],[-w*w,-2*z*w]])/fs)
    states=np.empty((len(t),2))
    states[0]=[amp,v]
    for i in range(1,len(t)):
        states[i]=step@states[i-1]
    q=states[:,0]
    x=np.array([700,3100,4500])+np.outer(q,[43000,-75000,156000])
    f=np.ones(len(t))
    if dirty:
        x+=np.outer(q*q,[180000,-320000,540000])
        x+=np.outer(t,[.3,-1.1,1.8])
        x+=rng.normal(size=x.shape)*[3,5,6]
        x=np.rint(x)
        f[51::227]=0
    marker=.02 if dirty and index%3==1 else 0.
    return (t,x,f,marker),w


def main(output):
    output.mkdir(exist_ok=True,parents=True)
    rows=[]
    for case in ('nominal','high_rate','disturbed'):
        for i,z in enumerate(RATIOS):
            args,w=generate(z,case,i)
            start=time.perf_counter()
            d=damping.analyze(*args)
            elapsed=time.perf_counter()-start
            m=mechanics.scope(d,dict(mass_kg=.06333333333333332),None,None)
            ratio=d.get('ratio')
            bounds=d.get('ratio_interval')
            c=2*.06333333333333332*w*z
            predicted=m.get('c_total_Ns_m')
            rows.append(dict(case=case,ratio=z,truth=group(z),predicted=d['regime'],fit=d['model'],
                correct=group(z)==d['regime'],identifiable=d['identified'],
                informative=d['identified'] or d['regime']=='single',estimated_ratio=ratio,
                ratio_abs_error=abs(ratio-z) if ratio is not None else None,
                c_abs_error=abs(predicted-c) if predicted is not None else None,
                interval_covers=bounds[0]<=z<=bounds[1] if bounds else None,
                fit_seconds=elapsed,slow_per_s=d.get('slow_per_s'),settling_s=d.get('settling_s')))
    def write(name,items):
        with (output/(name+'.csv')).open('w',newline='') as stream:
            w=csv.DictWriter(stream,fieldnames=items[0])
            w.writeheader()
            w.writerows(items)
    write('sweep',rows)
    confusion=[]
    summary=[]
    for case in ('nominal','high_rate','disturbed'):
        subset=[r for r in rows if r['case']==case]
        for label in sorted({r['truth'] for r in subset}):
            confusion.append(dict(case=case,truth=label,**{k:sum(x['truth']==label and x['predicted']==k for x in subset)
                                                         for k in damping.LABELS}))
        def mean(key):
            return round(float(np.mean([r[key] for r in subset if r[key] is not None])),7)
        counts={k:sum(r[k] for r in subset) for k in ['correct','identifiable','informative']}
        info=dict(case=case,attempts=len(subset),**counts,
            wrong_identified=sum(r['identifiable'] and not r['correct'] for r in subset),
            recovered_relaxations=sum(r['truth'] in ('over','strong','near') and r['informative'] for r in subset),
            ratio_mae=mean('ratio_abs_error'),c_mae_Ns_m=mean('c_abs_error'),
            interval_coverage=mean('interval_covers'),mean_seconds=mean('fit_seconds'))
        print(info,flush=True)
        summary.append(info)
    write('confusion',confusion)
    write('performance',summary)


if __name__=='__main__':
    main(Path(sys.argv[1]))
