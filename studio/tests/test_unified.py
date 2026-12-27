"""Offline tests. VS_V5 points at the supplied reader folder and VS_V3 at the private replay kit."""
import csv
import io
import os
import json
from pathlib import Path

import numpy as np
import pytest

from app.bench.unified import engine
from app.m3.service import improved
from test_bench import lab, wave


def sample(name):
    if not os.getenv('VS_V5'):
        pytest.skip('V5 fixtures not configured')
    return Path(os.environ['VS_V5'])/name


def post(lab,path,**kw):
    res=lab.post('/api/bench/'+path,json=kw)
    assert res.is_success,res.text[:550]
    return res.json()


@pytest.mark.parametrize('stem,ref,route',[
    ('Synthetic','DEMO_Output.json','V3'),('Mixed','DEMO_Mixed_Output.json','library')])
def test_import_estimate_assistant_and_exports(lab,stem,ref,route):
    f=sample('DEMO_'+stem+'.csv')
    r=lab.post('/api/bench/import',params=dict(name=f.name),content=f.read_bytes())
    assert r.is_success,r.text
    key=r.json()['keys'][0]
    assert post(lab,'result',key=key,density=915)['unified']['status']=='missing_release'
    post(lab,'action',action='review',key=key,marker=0)
    assert post(lab,'result',key=key)['unified']['status']=='density_required'
    if stem=='Mixed':
        assert post(lab,'result',key=key,density=915)['unified']['route']=='core'
    post(lab,'action',action='review',key=key,marker=0,manual=20)
    v=post(lab,'result',key=key,density=915,question='Estimate unknown fluid')
    u=v['unified']
    expected=json.loads(sample(ref).read_text())['trials'][0]
    assert u['route']==route and not u['validated'] and u['estimate_cP'] is v['verified_viscosity_cP'] is None
    assert u['dynamic_cP']==pytest.approx(expected['diagnostic_cP'],rel=1e-5)
    assert u['kinematic_cSt']==pytest.approx(expected['diagnostic_cSt'],rel=1e-5)
    for k in ('empirical_low','empirical_high'):
        assert u['records'][0][k]==pytest.approx(expected[k],rel=1e-5)
    assert u['records'][0]['models']['drag_physics_cP']==pytest.approx(expected['v4_cP'],rel=1e-5)
    assert any('Unvalidated estimate' in c['title'] for c in v['cards'])
    url='/api/bench/export/'+v['id']
    assert lab.get(url).json()['unified']==u
    export=next(csv.DictReader(io.StringIO(lab.get(url+'?kind=csv').text)))
    assert float(export['unified_dynamic_cP'])==u['dynamic_cP']
    assert not export['verified_viscosity_cP']
    assert lab.post('/api/bench/action',json=dict(action='review',key=key,role='standard')).status_code==400


def test_recorded_exclusions_and_repeats(lab):
    if not os.getenv('VS_V3'):
        pytest.skip('Private evidence absent')
    path=next((Path(os.environ['VS_V3'])/'evidence').glob('*.zip'))
    imported=lab.post('/api/bench/import',params=dict(name=path.name,role='water'),content=path.read_bytes())
    keys=imported.json()['keys']
    u=post(lab,'result',key=keys[0],density=998.3)['unified']
    assert u['status']=='missing_release' and u['usable']==6 and u['batch']=={}
    u=post(lab,'result',key=keys[1],density=998.3,same_sample=True)['unified']
    assert u['usable']==6 and u['attempts']==7 and u['batch']['median_cP']==u['dynamic_cP']
    assert u['records'][0]['diagnostic_cP']==pytest.approx(1.0265579681,rel=2e-5)
    assert not u['validated']


def test_fatal_gates_and_repeats():
    q=np.genfromtxt(sample('DEMO_Mixed.csv'),delimiter=',',names=True)
    t=q['time_s']
    x=np.column_stack([q[k] for k in ('bx','by','bz')])
    f=q['fresh_valid']
    assert engine.sense(t,x,f,None)['obs_status']=='missing_release'
    assert engine.sense(t,x,f,0,5100)['obs_status']=='clipped'
    assert engine.sense(t,x,np.zeros_like(f),0)['obs_status']=='stale'
    assert engine.sense(t+.03*(t>1),x,f,0)['obs_status']=='timing'
    obs=engine.sense(t,x,f,0)
    assert engine.diagnostic(dict(obs,obs_decay=10),915,20)['status']=='outside_sensor_or_density_range'
    rows=[]
    for i in range(8):
        # Vary counts, not just keys. Numerical fixture, no physical claims.
        v=engine.sense(t,x+np.round(np.sin(np.arange(len(t))+i))[:,None],f,0)
        rows.append(dict(engine.diagnostic(v,915,20),density_kg_m3=915,temperature_C=20))
    g=engine.pool(rows)
    assert g['joint_used']==8 and g['joint_cP']>0
    assert g['median_cP']==np.median([r['diagnostic_cP'] for r in rows])
    assert engine.pool(rows[:2])['status']=='too_few_releases'
    rows[0]['temperature_C']=20.51
    assert engine.pool(rows)['status']=='temperature_varies'
    rows[0].update(temperature_C=20,density_kg_m3=917)
    assert engine.pool(rows)['status']=='density_varies'


def test_gate_update_and_authority():
    def checks(*bias):
        return [dict(id=i,error=b) for i,b in enumerate(bias)]
    assert improved(checks(.08,-.05),checks(.04,-.01))
    assert not improved(checks(.03,.05),checks(-.02,.055))
    assert not improved(checks(.08,.05),checks(.01))
    assert not improved(checks(.05),checks(.05))
    r=dict(key='a',role='unknown',setup='other',raw_sha256='b',revision='rev',session='s',
           flags=[],original={},reason='test',temperature_c=20)
    args=(r,[r],1000,True,[],{}, {})
    assert engine.recommendation(*args)['status']=='setup'
    p=dict(status='CALIBRATED_ESTIMATE',dynamic_viscosity_cP=4.,kinematic_viscosity_cSt=4.,
           used=5,message='Within scope',indicative_error_fraction=.02)
    u=engine.recommendation(*args,p)
    assert u['validated'] and u['dynamic_cP']==4 and u['diagnostic_cP'] is None


def test_ai_releases_compute_slot_before_response(lab,monkeypatch):
    from app.bench import service
    from app.capacity import heavy
    import asyncio
    key=lab.post('/api/bench/import',params=dict(name='trace.csv'),content=wave()).json()['keys'][0]
    body=dict(key=key,density=915,question='Explain this result')
    report=post(lab,'result',**body)
    closed=[]
    async def tool(*args,**kwargs):
        with heavy():
            try:
                yield dict(event='selection',cards={})
            finally:
                await asyncio.sleep(.05)
                closed.append(True)
    monkeypatch.setattr(service.runtime,'select_tools',tool)
    ans=post(lab,'assistant',**body,consent=True,id=report['id'])
    assert ans['event']=='selection' and closed
    assert post(lab,'result',**body)['id']==report['id']
    with heavy():
        assert lab.post('/api/bench/result',json=body).status_code==409
