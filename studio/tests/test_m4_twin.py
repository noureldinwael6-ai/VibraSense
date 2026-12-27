"""M4 numerical limits, scoped geometry, recording and job acceptance."""
import csv
import io
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import storage,twin,twin_api
from app.m2.capture import load
from app.m3.repository import measured_setup
from app.server import app
from engines.mathlab import forward
from test_m3_calibration import geometry


@pytest.fixture(autouse=True)
def profile(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    storage.init()
    yield
    twin.virtual.mapped.cache_clear()
    twin_api._cache.clear()
    twin_api._jobs.clear()


@pytest.mark.parametrize('dry,expected',[(.1,'under'),(1.5,'over')])
def test_linear_passive_limit(dry,expected):
    # Scale spring and mass to put both damping regimes inside the accepted dry loss limit.
    c=twin.config(dict(k=1.,mass_g=25.,wall=0,history=0,added=0,rod_mm=0,dry=dry/2,cp=.1,
                       law='stokes',seconds=4,compare='none',memory_limited=True))
    result=twin.run(c,lambda *args:None)
    r=np.array(result['series'])
    m=c['mass_g']/1000
    damp=(c['dry']+6*np.pi*c['cp']*.001*c['radius_mm']*.001)/(2*m)
    omega2=c['k']/m
    t=r[:,0]
    if expected=='under':
        w=np.sqrt(omega2-damp**2)
        expected_x=c['stroke_mm']*np.exp(-damp*t)*(np.cos(w*t)+damp/w*np.sin(w*t))
    else:
        w=np.sqrt(damp**2-omega2)
        expected_x=c['stroke_mm']*((damp+w)*np.exp((-damp+w)*t)-(damp-w)*np.exp((-damp-w)*t))/(2*w)
    error=np.max(abs(r[:,1]-expected_x))
    assert error<.003
    assert np.isfinite(r).all() and r[0,1]==pytest.approx(12)
    assert np.all(np.diff(r[:,4])<=2e-9)
    assert result['convergence']['max_dx_over_stroke']<.001
    assert result['bank_note']=='Bank lookup disabled in low-memory mode.'
    print(expected,'max analytic x error mm',error,'peak energy gain J',max(np.diff(r[:,4])))


def test_production_fields_and_fault_reproducibility():
    c=twin.config(dict(seconds=8,noise=.02,spikes=.02,gaps=.07,angle=17,compare='law'))
    r=twin.run(c,lambda *args:None)
    a=np.array(r['series'])
    p,_=twin.params(c,c['cp'],c['law'])
    t,x,v,_,_=forward.simulate(p,c['seconds'],c['fs'],16,48)
    assert np.array_equal(t,a[:,0])
    np.testing.assert_allclose(a[:,1],1000*x[0],atol=1e-6)
    np.testing.assert_allclose(a[:,2],v[0],rtol=0,atol=0)
    assert np.any(a[:,8]) and np.any(a[:,17]==0)
    assert len(r['losses']['mu'])==81 and 0<r['losses']['valid_ticks']<161
    assert r['compare_stats']['law']=='stokes'
    b,good=twin.sensor(a[:,1]/1000,c)
    np.testing.assert_allclose(a[:,14:17],b)
    assert np.array_equal(a[:,17],good)


def test_geometry_water_and_original_replay():
    rig=measured_setup(geometry())
    c=twin.config(dict(setup=rig['id'],mass_g=500,sensor_mm=60,water=True))
    assert c['mass_g']==rig['mass_g'] and c['cp']==pytest.approx(.892739,rel=1e-5)
    for body in ({'stroke_mm':40},{'sensor_mount':'side','sensor_mm':30},{'depth_mm':5},{'seconds':60,'fs':200},{'cp':float('nan')}):
        with pytest.raises(ValueError):twin.config(body)
    narrow=measured_setup(dict(geometry(),gap_mm=12.1))
    with pytest.raises(ValueError):twin.config(dict(setup=narrow['id'],sensor_mm=60))
    trace=twin.replay('water_batch1_fault')
    raw=load('water_batch1_fault')
    assert trace['hash']==raw.raw_sha256 and trace['reason']
    assert trace['rows'][0][1:4]==list(raw.ticks[0][2:5])
    assert any(not r[4] for r in trace['rows'])


def await_job(client,id):
    for _ in range(600):
        r=client.get('/api/twin/'+id).json()
        if r['status'] in ('done','cancelled','error'):return r
        time.sleep(.05)
    pytest.fail('Twin job did not reach a terminal state.')


def test_job_progress_cancel_and_exports(monkeypatch):
    real=twin.run
    def slow(config,update):
        if config['seed']==123:
            for _ in range(100):
                update('Fixture integration batch',.25)
                time.sleep(.02)
        return real(config,update)
    monkeypatch.setattr(twin,'run',slow)
    with TestClient(app) as client:
        id=client.post('/api/twin',json={'seed':123}).json()['id']
        for _ in range(100):
            if client.get('/api/twin/'+id).json()['progress']>0:break
            time.sleep(.02)
        assert client.post('/api/twin',json={}).status_code==409
        assert client.post('/api/twin/'+id+'/cancel').json()['status']=='cancelling'
        assert await_job(client,id)['status']=='cancelled'
        assert client.get('/api/twin/'+id+'/result').status_code==409
        id=client.post('/api/twin',json={'seconds':2,'memory_limited':True}).json()['id']
        assert await_job(client,id)['status']=='done'
        r=client.get('/api/twin/'+id+'/result').json()
        j=client.get('/api/twin/'+id+'/export/json').json()
        assert twin.config(j['config'])==r['config']
        rows=list(csv.reader(io.StringIO(client.get('/api/twin/'+id+'/export/csv').text)))
        assert rows[0]==['scenario',*r['columns']] and len(rows)==1+len(r['series'])+len(r['compare'])
        assert [float(x) for x in rows[1][1:]]==r['series'][0]
        assert client.post('/api/twin/plan',json={'memory_limited':True}).status_code==400
        plan=client.post('/api/twin/plan',json={}).json()
        assert plan['recommended']==plan['candidates'][0]
        assert all(0<x['expected_log_sd_reduction']<1 and x['stroke_mm']<35 for x in plan['candidates'])
        cached=client.post('/api/twin',json=j['config']).json()
        assert cached['status']=='done' and cached['message']=='Restored computed scenario'
        assert client.get('/api/twin/'+cached['id']+'/result').json()==r



def test_saved_replay_is_release_aligned_masked_and_read_only():
    exp=storage.create_experiment(dict(name='Test only',density=998,kind='unknown'))
    meta=dict(eq=[11,22,33],held=[311,422,33],onset=1,count=5,capture_id=98)
    ticks=[[i,10000*i,311,422,33,status,valid] for i,(status,valid) in
           enumerate([(1,1),(1,1),(0,1),(3,1),(1,0)])]
    trial=storage.save_trial(exp['id'],'demo',meta,ticks,{},{},False,'Practice only',98)
    before=load(trial['id'])
    trace=twin.replay(trial['id'])
    np.testing.assert_allclose(trace['rows'][1],[0,.6,.8,0,1])
    assert trace['rows'][0][0]==-.01
    assert [row[-1] for row in trace['rows']]==[1,1,0,0,0]
    assert trace['source']=='demo' and trace['quality']=='Practice only'
    assert load(trial['id'])==before and not storage.get_trial(trial['id'])['accepted']


def test_long_relaxation_and_force_balance():
    config=twin.config(dict(cp=30000,seconds=60,fs=100,k=.5,other_cp=1,memory_limited=True))
    out=twin.run(config,lambda *args:None)
    rows=np.array(out['series'])
    assert len(rows)==6001 and np.isfinite(rows).all() and np.isfinite(out['compare']).all()
    np.testing.assert_allclose(rows[:,3]*out['stats']['effective_mass_kg'],rows[:,5:9].sum(axis=1),atol=1e-12)
    assert out['stats']['tail_fraction']>.05 and any('Extend the duration' in msg for msg in out['warnings'])
    assert out['compare_stats']['max_dx_over_stroke']>=0
    print('60 s tail/stroke',out['stats']['tail_fraction'],'relative step change',out['convergence']['max_dx_over_stroke'])
