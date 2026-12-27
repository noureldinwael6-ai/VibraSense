"""Offline replay of the supplied feature ledgers through the installed numerical engine.
Run with VS_V3 set to the local extracted kit and pass a new output directory.
"""
import os,sys,time,json
from pathlib import Path
import numpy as np
import pandas as pd

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'studio'))
from app.bench.v3 import risk,groups
from app.bench import water_linear as linear

kit=Path(os.environ['VS_V3'])
out=Path(sys.argv[1])
out.mkdir(parents=True,exist_ok=True)
def load(name):
    return pd.read_csv(kit/name)
PRIM=['layer','scaled','excess','quadratic']
KEY=['condition','model','scenario','seed']
def values(d):
    x=d[risk.INPUT].to_numpy(float,copy=True)
    x[d.signal.ne('fit')]=np.nan
    return x

results=[]
def summarize(key,d,cols):
    for col in cols:
        a=d[col].to_numpy()
        mask=np.isfinite(a)
        r=a[mask]/d.ref_cP.to_numpy()[mask]
        err=100*np.abs(r-1)
        n=len(d)
        if not n:continue
        row=dict(dataset=key,method=col,attempts=n,estimates=len(err),withheld=n-len(err),
                 coverage=100*len(err)/n,mean_abs_error=np.mean(err) if len(err) else None,
                 med_abs_error=np.median(err) if len(err) else None,factor2=int(((r<=.5)|(r>=2)).sum()),
                 false_returns_over20=int((err>20).sum()),false_return_pct=100*(err>20).mean() if len(err) else None)
        for k in (5,10,20):
            hits=int((err<=k).sum())
            row['within'+str(k)]=hits
            row[f'hit{k}_all_pct']=100*hits/n
            row[f'hit{k}_returned_pct']=100*hits/len(err) if len(err) else None
        results.append(row)

def check(d,name,field,cols,prefix=''):
    ref=load(name)
    count=0
    for row in ref[ref.method.isin(cols)].to_dict('records'):
        key=prefix+str(row[field])
        if 'family' in row:key+=' '+str(row['family'])
        if key.startswith('matched '):continue
        x=next(r for r in results if r['dataset']==key and r['method']==row['method'])
        for k in ['attempts','estimates','within10','within20','factor2','med_abs_error','mean_abs_error']:
            if k in row and not pd.isna(row[k]):
                assert np.isclose(row[k],x[k],rtol=1e-5,atol=1e-6),(key,row['method'],k,x[k],row[k])
        count+=1
    print('PASS',name,count,'summary rows',flush=True)

def same(actual,prior,cols):
    for col in cols:
        np.testing.assert_allclose(actual[col],prior[col],rtol=1e-5,atol=1e-8,equal_nan=True,err_msg=col)

def score(path,prior):
    d=load(path)
    before=time.perf_counter()
    predicted=risk.evaluate(values(d))
    elapsed=time.perf_counter()-before
    print('Scored',path,len(d),'in',round(elapsed,3),'seconds',flush=True)
    d=d.assign(**predicted)
    ref=load(prior)
    keys=[k for k in KEY if k in ref]
    assert len(keys)>=3 and (d[keys].values==ref[keys].values).all()
    same(d,ref,['v3','v3_candidate','lower','upper','scale','screening'])
    print('PASS all standard decisions, bounds, scales and proposals',flush=True)
    return d.merge(refs,on='condition',validate='many_to_one'),elapsed

def equal(key,df):
    v=df[df.v2.notna()]
    a=df[df.v3_candidate.notna()].nsmallest(len(v),'scale')
    if len(a):
        assert len(a)==len(v)
        summarize('equal '+key,v,['v2'])
        summarize('equal '+key,a,['v3_candidate'])

def repeat_rows(part,n,fixed):
    assert len(part)%n==0
    assert part.groupby(np.arange(len(part))//n)[['condition','model']].nunique().max().max()==1
    x=values(part).reshape(-1,n,len(risk.INPUT))
    res=groups.repeated(x,fixed)
    med=part.groupby(np.arange(len(part))//n).v2.median().values
    return part.iloc[::n].reset_index(drop=True).assign(**res,v2_any=med)

def matched(d):
    prev=d[d.locked>0].assign(water=False)
    q=pd.concat([load('paired_signals.csv.gz'),prev],ignore_index=True)
    keys=['locked','model']
    q['group']=q.groupby(keys,sort=True).ngroup()
    q=q.sort_values(['group','water','seed'])
    g=q.groupby('group')
    assert len(g)==3564 and g.size().eq(12).all() and g.water.sum().eq(4).all()
    assert g.condition.nunique().eq(1).all() and g.seed.nunique().eq(12).all()
    x=values(q).reshape(-1,12,len(risk.INPUT))
    design=np.where(q.locked.values[::12]<190000000,'shared',
                    np.where(q.model.isin(PRIM).values[::12],'fresh',q.model.values[::12]))
    # This is a sealed virtual fixture library. No labels, reference target or raw observations.
    np.savez_compressed(out/'paired_features.npz',sample=x[:,:8],water=x[:,8:],design=np.array(design,dtype='U8'))
    tick=time.perf_counter()
    estimates=groups.paired(x[:,:8],x[:,8:])
    elapsed=time.perf_counter()-tick
    m=q.iloc[::12][['group','condition','locked','model']].reset_index(drop=True).assign(**estimates)
    ref=load('matched_water.csv.gz')
    assert (m[['group','condition','locked','model']]==ref[['group','condition','locked','model']]).all().all()
    same(m,ref,['reported','candidate','lower','upper'])
    m=m.merge(refs,on='condition')
    m['test']=np.where(m.locked<190000000,'same_2376',np.where(m.model.isin(PRIM),'fresh_792',m.model))
    for t,sub in m.groupby('test'):
        for fam,df in [('All',sub),*list(sub.groupby('family'))]:
            summarize('pair '+t+' '+fam,df,['candidate','reported'])
    check(m,'matched_water_summary.csv','test',['reported','candidate'],'pair ')
    m.to_csv(out/'matched.csv',index=False)
    print('PASS selected virtual groups',m.query("test=='fresh_792' and reported==reported").group.head().tolist(),flush=True)
    return elapsed

t0=time.perf_counter()
refs=load('v2/lab/references.csv')[['condition','fluid','temp_C','family','ref_cP']]
d,original=score('replay.csv.gz','final_v3.csv.gz')
same(d,load('predictions.csv.gz'),['base','v2','strict'])
u=d[d.seed<50000000]
assert len(u)==47520 and u.condition.nunique()==198 and not u.duplicated(KEY).any()
before=load('v2/lab/trials.csv.gz')
cal=linear.Calibration(risk.A,risk.G,('sim-control',),linear.FIT_ID,'sim',0)
before['v1']=[linear.predict(cal,r.decay_per_s,source='sim-sample',setup_key='sim',fit_id=linear.FIT_ID,usable=True)['dynamic_cp']
              if r.status=='estimate' else np.nan for r in before.itertuples()]
np.testing.assert_allclose(before.v1,before.estimate_cP,equal_nan=True,rtol=1e-5)
d=d.merge(before[KEY+['v1']],on=KEY,how='left',validate='one_to_one')
d=d.merge(load('water_stress.csv.gz')[KEY+['water_projection']],on=KEY,how='left',validate='one_to_one')
u=d[d.seed<50000000]
f=d[d.seed.between(52000000,61000000)]
a=u[u.model.isin(PRIM)]
b=a[a.scenario=='random']
assert len(a)==31680 and len(b)==19008 and len(u)==47520
keep=a.v3.notna()
np.testing.assert_allclose(a.loc[keep,'v2'],a.loc[keep,'v3'],rtol=1e-6)
assert not u[u.scenario.isin(['gap','clip','stale'])].v3.notna().any()
print('PASS grid, cases, controls and identical retained outputs',flush=True)
cols=['v1','v2','v3']
summarize('All 47520',u,cols)
for k,r in a.groupby('condition'):summarize(f'Condition {k}',r,cols)
grid={'Primary':a,'Combined':b,'Nominal':a[a.scenario=='nominal'],'Single stress':a[~a.scenario.isin(['nominal','random'])]}
for k,r in a.groupby('family'):
    grid[k]=r
    grid[k+' combined']=r[r.scenario=='random']
for k,r in b.groupby('model'):grid[k+' combined']=r
for k,r in u[~u.model.isin(PRIM)].groupby('model'):grid[k+' control']=r
for k in ['familiar','shift','blend']:
    sub=f[f.model.isin(PRIM)] if k=='familiar' else f[f.model==k]
    for s,r in sub.groupby('scenario'):grid['fresh '+k+' '+s]=r
grid['fixed setup']=d[d.locked>0]
for k,sub in grid.items():
    summarize(k,sub,cols+['water_projection','base','strict','screening','v3_candidate'])
    equal(k,sub)
for k,sub in [('Primary',a),('Combined',b)]:
    summarize('same returned '+k,sub[sub.v3.notna()&sub.v2.notna()],['v2','v3'])
for k,sub in a.groupby('scenario'):summarize('scenario '+k,sub,cols)
check(d,'comparison.csv','group',['v2','v3','base','strict','screening','v3_candidate','water_projection'])
pair=matched(d)
groups._tree.cache_clear()
c,confirm=score('confirmation_signals.csv.gz','confirmation.csv.gz')
same(c,load('confirmation.csv.gz'),['v2','base'])
rept=time.perf_counter()
pool=repeat_rows(c,8,False)
same(pool,load('confirmation_repeats.csv'),['rep_report','rep_candidate','v2_any'])
for k in ['familiar','blend','shift']:
    for part,methods in [(c,['v2','v3','screening','base','v3_candidate']),(pool,['v2_any','rep_candidate','rep_report'])]:
        sub=part[part.model.isin(PRIM)] if k=='familiar' else part[part.model==k]
        summarize('confirm '+k,sub,methods)
        if part is c:equal('confirm '+('original laws' if k=='familiar' else k),sub)
check(c,'confirmation_summary.csv','group',['v2','v3','v2_any','rep_candidate','rep_report'],'confirm ')
check(c,'equal_count.csv','group',['v2','v3_candidate'],'equal ')
cases=load('repeat_cases.csv.gz')
for design,n,fix in [('independent_8',8,False),('independent_24',24,False),('shared_8',8,True),('shared_as_independent',8,False),('fresh_4',4,False),('shifted_4',4,False)]:
    if design.startswith('independent'): sub=b
    elif design.startswith('shared'): sub=d[d.locked>0]
    else:sub=f[(f.scenario=='random')&(f.model.isin(PRIM)==design.startswith('fresh'))]
    g=repeat_rows(sub.sort_values(['condition','model','seed']),n,fix)
    same(g,cases[cases.design==design],['rep_report','rep_candidate','v2_any'])
    summarize('repeats '+design,g,['v2_any','rep_report','rep_candidate'])
    print('PASS repeats',design,len(g),flush=True)
check(g,'repeat_summary.csv','design',['v2_any','rep_report','rep_candidate'],'repeats ')
pd.DataFrame(results).to_csv(out/'benchmarks.csv',index=False,float_format='%.9g')
timing=dict(replay_72468_s=original,confirm_9504_s=confirm,paired_3564_s=pair,repeat_checks_s=time.perf_counter()-rept,wall_s=time.perf_counter()-t0)
(out/'timing.json').write_text(json.dumps(timing,indent=2))
print('PASS',timing)
