"""Synthetic stress checks. No device, user profile or calibration promotion."""
import csv
import io
import json

import numpy as np
import pytest

from app import adaptive, motion, storage
from app.bench import catalog
from app.bench.unified import damping, mechanics, archive
from app.m3 import repository
from test_bench import lab
from test_m3_calibration import geometry
from test_unified import post


def trial(t,y,marker=0,**kw):
    return damping.analyze(t,np.outer(y,[1000.,-1500.,7100.]),np.ones(len(t)),marker,**kw)


def test_poles():
    t=np.arange(1001)/100
    for w in [1.,9.,90.]:
        for z in (1-1e-12,1,1+1e-12):
            a,v=damping.basis(t,z*w,w)
            np.testing.assert_allclose(a,(1+w*t)*np.exp(-w*t),atol=1e-10)
            np.testing.assert_allclose(v,t*np.exp(-w*t),atol=1e-10)
        a,b=damping.rates(1e8,w)
        assert a*b==pytest.approx(w*w)
        assert a+b==pytest.approx(2e8)


@pytest.mark.parametrize('z,regime',[(0,'undamped'),(.001,'light'),(.5,'under'),(.999,'near'),
                                     (1,'near'),(1.001,'near'),(2,'over'),(5,'strong'),(100,'single')])
def test_free_response(z,regime):
    t=np.arange(3600)/100
    a,v=damping.basis(t,z*6,6)
    d=trial(t,a)
    assert d['regime']==regime
    m=mechanics.scope(d,dict(mass_kg=.06,k=2.16),998,15)
    if regime=='single':
        assert d['ratio'] is d['fast_per_s'] is None and not m['capability']['coefficient']
    else:
        assert d['ratio']==pytest.approx(z,abs=.0011)
        assert m['c_total_Ns_m']==pytest.approx(.72*z,abs=.001)
        assert m['c_critical_Ns_m']==pytest.approx(.72,abs=.001)
        assert m['discriminant']==pytest.approx(.72**2*(z*z-1),abs=.002)
        if regime=='over':
            assert d['slow_per_s']*d['fast_per_s']==pytest.approx(36)
    assert not m['capability']['validated']
    json.dumps(d,allow_nan=False)


def test_faults():
    t=np.arange(1600)/100
    y=np.cos(t*9)
    assert trial(t,y,None)['warnings']==['marker']
    assert trial(t,y,17)['warnings']==['marker']
    assert trial(t,np.ones_like(y))['regime']=='unresolved'
    assert trial(t,5*y)['warnings']==['clipped']
    assert trial(t,np.maximum(.35,np.exp(-t)),rest=[0.,0.,0.])['regime']=='unresolved'
    assert trial(t,t/20)['regime']=='unresolved'
    assert trial(t,np.exp(-t/100))['regime']=='unresolved'
    assert trial(t,np.exp(.065*t)*y)['regime']=='growth'
    assert trial(t,y+.36*np.cos(t*5.5))['regime']=='mixed'
    assert trial(t,y+.4*(t>.62))['regime'] in ('mixed','unresolved')
    assert trial(t,np.exp(-.06*t)*y/(1+2*(1-np.exp(-.06*t))))['model']=='quadratic envelope'
    assert trial(t,np.random.default_rng(501).normal(0,.01,len(y)))['regime']=='unresolved'
    x=np.outer(y,[5,300,2000])
    assert damping.analyze(t,x,t<5,0)['warnings']==['stale']
    assert damping.analyze(t,x,t>.1,0)['warnings']==['gap']
    assert damping.analyze(t,x,np.abs(t-3)>.3,0)['warnings']==['gap']
    assert damping.analyze(t,x,t!=2,0)['samples']==1599
    t[12]=t[11]
    assert damping.analyze(t,x,t>=0,0)['warnings']==['invalid_clock']


def test_evidence_required_for_slow_approximation(lab):
    t=np.arange(1800)/100
    d=trial(t,np.exp(-.35*t))
    assert d['regime']=='single'
    def assess(record):
        key=record['id']
        rig=mechanics.apparatus(catalog.setup(key),storage.get_apparatus(key))
        return mechanics.scope(d,rig,1050,10)
    static=repository.measured_setup(geometry())
    assert 'slow_approx_Ns_m' not in assess(static)
    args=dict(geometry(),dynamic_k_Nm=7,dynamic_u_Nm=.1,dynamic_evidence='test',mass_upper_g=100)
    measured=repository.measured_setup(args)
    assert measured['id']!=static['id']
    m=assess(measured)
    assert m['slow_approx_Ns_m']==pytest.approx(20)
    lo,hi=m['slow_approx_interval']
    assert lo<20<hi and not m['capability']['viscosity']
    assert 'slow_approx_Ns_m' not in assess(repository.measured_setup(dict(args,mass_upper_g=2000)))
    with pytest.raises(ValueError):
        repository.measured_setup(dict(args,dynamic_evidence=''))


def test_live_buffer():
    t=np.arange(1900)/100
    held=np.array([100,200,3000])
    eq=np.zeros(3)
    y=np.exp(-.15*np.maximum(t-3.4,0))
    output={'cue_s':3}
    args=(output,eq,np.ones(3),held,'No departure')
    result=motion.slow_departure(t,np.outer(y,held),*args)
    assert result[0]>0 and 3.3<output['release_s']<3.6
    assert motion.slow_departure(t,np.outer(np.ones_like(t),held),*args)=='No departure'
    for target,age,data,want in [(20,17,np.sin(9*t[:200]),35),(20,18,y[-200:],30),
                              (20,18,y[-120:],20),(50,47,np.cos(9*t[:200]),60),
                              (60,59,y[-200:],60),(20,19,np.zeros(200),20)]:
        assert adaptive.extend(target,age,data,.0001)[0]==want


def test_learning():
    def record(i):
        return dict(setup='A',firmware='A',sensor='X',stroke_mm=15,protocol='X',temperature_c=20,
                    density=1000,flags=[],role='standard',reference_source='fixture',reference_cp=i*100,
                    verified_source=True,session=str(i),raw_sha256=str(i),
                    damping=dict(regime='single',r2=.999,relaxation_s=i))
    rows=[record(i) for i in range(1,5)]
    target=record(2.5)
    assert mechanics.learn(rows,target)['comparison_cP']==250
    for change in [dict(temperature_c=25),dict(setup='B'),dict(verified_source=False),
                   dict(role='unknown'),dict(raw_sha256='2.5'),dict(damping={'regime':'over'})]:
        assert mechanics.learn([dict(rows[0],**change)]+rows[1:],target) is None


def test_history_ai_and_exports(lab):
    t=np.arange(1600)/100
    body='time_s,bx,by,bz,fresh_valid\n'+''.join(f'{x:.2f},300,200,{round(10100*np.exp(-.55*x))},1\n' for x in t)
    raw=body.encode()
    key=lab.post('/api/bench/import',params=dict(name='trace.csv'),content=raw).json()['keys'][0]
    post(lab,'action',action='review',key=key,marker=0,manual=20)
    v=post(lab,'result',key=key,density=915,question='Explain damping')
    u=v['unified']
    d=u['damping']
    assert d['regime']=='single' and u['motion_usable']==1
    assert d['relaxation_s']==pytest.approx(1/.55,rel=.01)
    assert u['usable']==0 and not u.get('dynamic_cP') and not u['validated']
    assert d['label'] in json.dumps(v['cards'])
    url='/api/bench/export/'+v['id']
    assert lab.get(url).json()['unified']['damping']==d
    assert next(csv.DictReader(io.StringIO(lab.get(url+'?kind=csv').text)))['damping_regime']=='single'
    with storage.connect() as db:
        row=catalog.load(db,key)
        assert archive.summaries(db)[row['revision']]==d['label']
        db.execute('DELETE FROM bench_damping')
    assert archive.archived(row)['regime']=='single'
    with storage.connect() as db:
        assert db.execute('SELECT data FROM bench_files').fetchone()[0]==raw


def test_resuming_extended_observation():
    from types import SimpleNamespace
    from datetime import datetime
    from app.recording_limits import CaptureLimits,validate
    import sqlite3
    db=sqlite3.connect(':memory:')
    db.execute('CREATE TABLE events (kind TEXT,created TEXT,detail TEXT)')
    journal=SimpleNamespace(folder='test',origin={},db=db)
    stamp=datetime.now()
    for kind,detail in [('capture_plan',dict(plan=validate(dict(duration_s=92,stop_after_mark=True)),epoch=stamp.timestamp()-5)),
                        ('observed_return',dict(index=500)),('adaptive_extension',dict(seconds=35))]:
        db.execute('INSERT INTO events VALUES(?,?,?)',(kind,stamp.isoformat(),json.dumps(detail)))
    resumed=CaptureLimits(journal,None,True)
    assert resumed.marked==pytest.approx(5) and resumed.plan['post_s']==35
    db.close()


@pytest.mark.parametrize('kind',['known','unknown'])
def test_pc_slow_capture_and_history(lab,kind):
    from test_m1_acquisition import experiment
    from pathlib import Path
    eid=experiment(kind,release_mm=20,apparatus='measured-60g')
    ex=storage.get_experiment(eid)
    t=np.arange(3300)/100
    y=np.exp(-.14*np.maximum(0,t-3.2))
    rows=[(i,i*10000,100,3500,7000+round(6000*v),5,1) for i,v in enumerate(y)]
    refs=dict(eq=[100,3500,7000,1,1,1],stretch=[100,3500,13000,1,1,1])
    meta=dict(protocol=adaptive.PROTOCOL,reason='RAW_HOLD_DONE',references=refs,count=len(rows),
              cue_s=3,stretch_mm=20,onset=-1,identity=dict(firmware='5.1'))
    out=motion.analyze(ex,meta,rows)
    assert out[1]['motion']['release_s']==pytest.approx(3.2,abs=.15)
    saved=storage.save_trial(eid,'physical',meta,rows,*out)
    folder=Path(saved['folder'])
    before=(folder/'raw.csv').read_bytes()
    d=storage.get_trial(saved['id'])['analysis']['damping']
    assert d['regime']=='single' and d['slow_per_s']==pytest.approx(.14,abs=.002)
    assert d['mechanics']['effective_mass_kg']>.06
    key=catalog.live(eid)[0]
    v=post(lab,'result',key=key)
    assert v['unified']['damping']['regime']=='single'
    assert v['trial']['role']==('standard' if kind=='known' else 'unknown')
    assert not v['unified'].get('dynamic_cP') and not saved['accepted']
    assert (folder/'raw.csv').read_bytes()==before


def test_stepwise_fixture_is_flagged():
    # Earlier pipe fixture held the same XYZ value for 5 ticks while marking
    # all 5 fresh. This creates steps larger than 9% of travel after launch.
    t=np.arange(3800)/100
    stepped=np.floor(np.arange(len(t))/5)/20
    y=np.exp(-.23*stepped)*np.cos(8.75*stepped)
    d=trial(t,y,.04)
    assert d['regime']=='unresolved' and not d['viscosity_supported']
    assert any('Abrupt residual' in msg for msg in d['warnings'])
