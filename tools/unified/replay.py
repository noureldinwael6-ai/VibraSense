"""Run with the merged, private V5 lab after generating fresh, unlisted, history and fixed.
Usage: python tools/unified/replay.py STUDY OUTPUT. No production DB or devices.
"""
from pathlib import Path
import hashlib, sys, time, warnings
import numpy as np
import pandas as pd
study, dest = (Path(s).resolve() for s in sys.argv[1:])
dest.mkdir(exist_ok=True,parents=True)
sys.path[:0]=[str(study),str(Path(__file__).resolve().parents[2]/'studio')]
from app.bench.unified import fusion as engine
from reader5 import infer,frame
from controls import fit_controls,profile
from app.bench.unified import observe
from paired5 import make_pair
from concurrent.futures import ProcessPoolExecutor

keys=['condition','model','scenario','seed']
def load(n):
    return pd.read_csv(study/(n+'.csv.gz'),low_memory=False)

def metrics(group,method,x,y,l=None,h=None,baseline=None):
    x,y=np.asarray(x,float),np.asarray(y,float)
    valid=np.isfinite(x)
    err=abs(x[valid]/y[valid]-1)*100
    n,k=len(x),valid.sum()
    r=dict(group=group,method=method,n=n,returned=k,withheld=n-k,coverage_pct=100*k/n,
           hit10=int(sum(err<=10)),hit10_pct=100*sum(err<=10)/n,hit20_pct=100*sum(err<=20)/n,
           medape_pct=np.median(err) if k else None,mape_pct=err.mean() if k else None,
           over_factor2=int(((x>2*y)|(x<y/2)).sum()))
    if l is not None and k:r.update(band_pct=100*sum((l<=y)&(y<=h)&valid)/k)
    if baseline is not None:
        miss=~np.isfinite(baseline)
        r.update(additional=int(sum(valid&miss)),recovery_pct=100*sum(valid&miss)/max(1,sum(miss)))
    return r

def water():
    from controls import read,zipfile,json
    cfg,refs,raw,air=fit_controls()
    vals=[]
    with zipfile.ZipFile(study/'evidence/vibrasense_d2606683_experiment.zip') as arc:
        data=[]
        for i,r in pd.read_csv(arc.open('trial_features.csv')).iterrows():
            df=pd.read_csv(arc.open(r.raw_path))
            data.append((str(i+1),(df.t_us.to_numpy()/1e6,df[['bx','by','bz']].to_numpy(),df.fresh_valid.to_numpy()),
                         json.loads(arc.read(r.processed_path))['motion'].get('release_s')))
    for label,f,m in [('prior','350561679',47.6),('stale','803904681',2.)]:
        data.append((label,read(study/f'evidence/RAW1-{f}-1.csv'),m))
    for tid,tr,mark in data:
        train=refs.loc[refs.trial!=tid]
        c=profile(air,train)
        c['water_gain']=float(np.median(train.reference/(train.decay-c['air_rate'])))
        q=observe.observe(*tr,release_s=mark,rail=32767,air_hz=air['midpoint_hz'])
        x=engine.columns([dict(density=998.3,**{'obs_'+k:v for k,v in q.items()})])
        vals.append(engine.infer(x,c)[0]['fusion'][0])
    w=pd.read_csv(study/'results/water5.csv')
    w['integrated']=vals
    np.testing.assert_allclose(vals,w.v5,rtol=1e-5,equal_nan=True)
    w.to_csv(dest/'water.csv',index=False)
    return [metrics('water-holdout',m,w[m][:7],w.ref_cP[:7]) for m in ['constant','v3','v4','v5','integrated']]

def main():
    for line in (study/'results/frozen.txt').read_text().splitlines():
        h,p=line.split('  ')
        assert hashlib.sha256((study/p).read_bytes()).hexdigest()==h,p
    results=water()
    print('Water OK',results[-1],flush=True)
    if not (study/'inputs/paired.csv.gz').exists():
        s=load('inputs/paired_signals')
        with ProcessPoolExecutor(max_workers=4) as pool:
            jobs=[(r.condition-1,r.model,r.seed,r.locked) for r in s[~s.water].itertuples()]
            pd.DataFrame(pool.map(make_pair,jobs,chunksize=24)).to_csv(study/'inputs/paired.csv.gz',index=False)
    archive=load('results/all_outputs')
    a=load('inputs/features')
    a=a.rename(columns={k:'obs_'+k for k in ('status','path','decay','omega','decay_se','omega_se')})
    old=pd.concat([load('inputs/replay'),load('inputs/confirmation_signals')])
    old=old.merge(a,on=keys,validate='1:1')
    cols=keys+['signal']+[k for k in engine.MEASURED if k not in ('temp_read','density')]
    allx=pd.concat([v[cols] for v in [old,*[load('inputs/'+s) for s in
                   ('fresh','unlisted','history_features','fixed','paired')]]],ignore_index=True)
    z=archive.merge(allx,on=keys,suffixes=('_arch',''),validate='1:1')
    assert len(z)==len(archive)==127152,len(z)
    print("Regenerated status mismatches",z[z.obs_status!=z.obs_status_arch].groupby("block").size().to_dict(),flush=True)
    d=z[['signal',*engine.MEASURED]].copy()
    start=time.perf_counter()
    pred,core=engine.infer({k:d[k].to_numpy() for k in d})
    elapsed=time.perf_counter()-start
    print(len(z),'app seconds',elapsed,flush=True)
    z['app']=pred['fusion']
    z['low'],z['high']=pred['empirical_low'],pred['empirical_high']
    z['drag']=pred['drag_physics_cP']
    z['specialist']=pred['v3']
    z['blind']=np.where(np.isfinite(z.specialist),z.specialist,pred['core'])
    z['production_v2']=pred['v2']
    z['v5_deployment']=infer(d).fusion
    a=z.app.to_numpy()
    b=z.v5_deployment.to_numpy()
    print('Different availability',sum(np.isfinite(a)!=np.isfinite(b)),'max relative',np.nanmax(abs(a/b-1)),flush=True)
    np.testing.assert_allclose(a,b,rtol=1e-6,equal_nan=True)
    assert z.loc[z.scenario.isin(['gap','clip','stale']),'app'].isna().all()
    np.savez(study/"results/replay-cache.npz",matrix=core,app=a,v5_deployment=b,low=pred["empirical_low"],high=pred["empirical_high"])
    catalog=pd.read_csv(study/'lab/references.csv')
    z=z.merge(catalog[['condition','family']],on='condition',how='left')
    early=load('lab/earlier_estimates')
    z=z.merge(early[keys+['v1']],on=keys,how='left',validate='1:1')
    fresh=z[z.block=='fresh']
    for label,t in [('all',z),('nominal',z[(z.scenario=='nominal')&(z.block=='main')]),
                    ('cooking',fresh[fresh.family=='Cooking oil']),('glycerol',fresh[fresh.family=='Glycerol']),
                    ('viscous>=1000',fresh[fresh.ref_cP>=1000]),('unseen',fresh[fresh.model=='unseen']),
                    ('memory',fresh[fresh.model.str.startswith('history')]),
                    ('common',fresh.dropna(subset=['app','v5_cP','v3_candidate','v4'])),
                    *list(z.groupby('block'))]:
        if not len(t):continue
        for k in ('v1','v2','v3','v3_candidate','v4','v5_cP','production_v2','specialist','drag','blind','v5_deployment','app'):
            if k=='v1' and t[k].isna().all():continue
            band=(t.low,t.high,t.specialist) if k=='app' else ((t.empirical_low,t.empirical_high,t.v3) if k=='v5_cP' else ())
            results.append(metrics(label,k,t[k],t.ref_cP,*band))
    for block in ['fixed','fresh']:
        f=z[z.block==block].sort_values(['condition','model','seed'])
        groups=f.index.to_numpy().reshape(-1,8)
        assert (f.groupby(['condition','model']).size()==8).all()
        m=(pred['route']!='none')&(d.obs_path=='transient').to_numpy()
        idx=np.full(len(m),-1)
        idx[m]=np.arange(sum(m))
        joint,n=engine.pooled({k:d[k].to_numpy()[m] for k in d},core[m],idx[groups])
        y=z.ref_cP.to_numpy()[groups[:,0]]
        q=a[groups]
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            med=np.nanmedian(q,axis=1)
        usable=np.isfinite(q).sum(1)
        med[usable<3]=np.nan
        results.append(metrics(block+'_8','median',med,y))
        results.append(metrics(block+'_8','joint',np.where((usable>=4)&(n>=3),joint[:,2],np.nan),y))
        hist=load('results/'+('fixed' if block=='fixed' else 'locked')+'_batches')
        for k in ['joint','fusion_median']:
            results.append(metrics(block+'_8','study_'+k,hist[k],hist.ref_cP))
    pd.DataFrame(results).to_csv(dest/'scores.csv',float_format='%.6g',index=False)
    print('OK',flush=True)
if __name__=='__main__':main()
