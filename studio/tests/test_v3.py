"""V3 acceptance checks with local evidence or in-memory fixtures only."""
import csv
import io
import json
import math
import os
from pathlib import Path
import numpy as np
import pytest

from app import storage
from app.bench import catalog, service
from app.bench.v3 import measured, risk, groups
from test_bench import lab, wave


def test_recorded_holdouts(lab):
    if not os.getenv('VS_V3'):
        pytest.skip('Set VS_V3 to the private replay kit')
    kit=Path(os.environ['VS_V3'])
    keys=[]
    for f,role in zip(sorted((kit/'evidence').iterdir()),['transfer','negative','air','water'],strict=True):
        result=lab.post('/api/bench/import',params=dict(name=f.name,role=role),content=f.read_bytes())
        assert result.is_success
        keys+=result.json()['keys']
    assert len(set(keys))==10
    assert lab.post('/api/bench/action',json=dict(action='review',key=keys[0],marker=47.6)).is_success
    owner=lab.post('/api/bench/action',json=dict(action='create',name='Water replay',keys=keys)).json()['owner']
    def analyze(key):
        return lab.post('/api/bench/result',json=dict(key=key,owner=owner,question='Compare with water')).json()
    assert analyze(keys[1])['v3']['status']=='stale'
    assert analyze(keys[3])['v3']['status']=='no_marker'
    expected=list(csv.DictReader((kit/'water_results.csv').read_text().splitlines()))
    for k,q in zip(keys[4:],expected[3:],strict=True):
        r=analyze(k)
        v=r['v3']
        assert v['classification']=='recoverable' and v['original_decision']=='Excluded'
        assert r['verified_viscosity_cP'] is v['physical_cP'] is None
        assert v['release_s']==pytest.approx(float(q['release_s']))
        assert v['accepted']==int(q['windows'])
        assert k not in v['training_ids'] and len(v['training_ids'])==5
        assert v['net_decay_per_s']==pytest.approx(float(q['net_s_inv']),rel=1e-5)
        assert v['water_equivalent_cP']==pytest.approx(float(q['other_trials_cP']),rel=1e-5)
        assert v['conditional_prior_cP']==pytest.approx(float(q['prior_only_cP']),rel=1e-5)
        assert v['sensitivity_cP']==pytest.approx([float(q['sensitivity_low']),float(q['sensitivity_high'])],rel=1e-5)
        assert v['repeated']['used']==6 and v['repeated']['total']==7
        assert v['mape_pct']==pytest.approx(1.40754,abs=.0001)
        assert r['cards'][-1]['title']=='V3 · motion recovery'
    output=lab.get('/api/bench/export/'+r['id']).json()
    assert output['v3']==v
    data=lab.get('/api/bench/export/'+r['id']+'?kind=csv').text
    assert float(next(csv.DictReader(io.StringIO(data)))['v3_water_equivalent_cP'])==v['water_equivalent_cP']
    # A changed target label must not enter its own gain.
    assert lab.post('/api/bench/action',json=dict(action='review',key=k,manual=30.)).is_success
    changed=analyze(k)['v3']
    assert changed['water_equivalent_cP']==v['water_equivalent_cP']
    assert changed['scoring_reference_cP']!=v['scoring_reference_cP']
    unknown=lab.post('/api/bench/import?name=unknown.csv',content=wave(d=.35,delay=5,length=26)).json()['keys'][0]
    value=analyze(unknown)
    assert value['v3']['water_equivalent_cP'] is value['v3']['physical_cP'] is None
    params=dict(action='associate',key=unknown,owner=owner,id=value['id'],question='Compare with water')
    link=lab.post('/api/bench/action',json=params)
    assert link.is_success,link.text[:240]
    assert lab.get('/api/bench/library').json()['links'][value['trial']['session']]['revision']==value['calibration']
    with storage.connect() as db:
        model=catalog.get_model(db,owner)
    assert measured.assess(dict(value['trial'],setup='changed'),[],model)['status']=='incompatible'


def test_negative_controls():
    t=np.arange(2200)/100
    y=np.column_stack([np.sin(9*t),np.cos(9*t),np.sin(9*t+.3)])*np.exp(-.2*t[:,None])
    ok=np.ones(len(t))
    def run(t=t,x=y,v=ok,rel=1):
        return measured.historical_water(t,x,v,release_s=rel,air_hz=1.4,air_decay=.006,
                                         calibration_gain=4.,rail=32767)['status']
    assert run(rel=None)=='no_marker'
    gap=np.delete(np.arange(len(t)),600)
    assert run(t[gap],y[gap],ok[gap])=='gap'
    ok[650]=0
    assert run()=='stale'
    y[900]=32767
    assert run()=='clipped'
    assert risk.simulate_reading(t,y,ok,release_s=1,rail=32767)['status']=='simulation_required'
    assert risk.simulate_reading(t,y,ok,release_s=None,rail=32767,synthetic=True,density_kg_m3=800)['status']=='no_marker'


def test_virtual_isolation(lab):
    path='/api/bench/virtual'
    q=dict(group=2379,control=2379)
    for bad in [dict(q,control=1),dict(q,synthetic=True),dict(q,group=-2),dict(q,water=[])]:
        assert lab.post(path,json=bad).status_code==400
    a=lab.post(path,json=q).json()
    assert a['physical_cP'] is None and a['provenance']=='simulation only'
    assert a['matched']['virtual_cP'] and len(a['v3'])==8 and len(a['risk'])==8
    r=lab.get('/api/bench/library').json()
    assert not r['records'] and not r['models']
    no=np.full((1,8,len(risk.INPUT)),np.nan)
    assert np.isnan(groups.paired(no,no[:,:4])['reported'][0])
    assert np.isnan(groups.repeated(no)['rep_report'][0])
