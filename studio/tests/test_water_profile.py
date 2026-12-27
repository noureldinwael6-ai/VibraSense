"""Integration against the private add-on, kept outside all runtime distributions."""
import copy
import csv
import io
import json
import os
from pathlib import Path

import numpy as np
import pytest

from app import storage
from app.bench import catalog, model, service, water_linear, water_profile, xyz_fit
from test_bench import lab, wave


def check_scores(actual, expected):
    for k in ('linear_mape_pct','max_ape_pct','boundary_mape_pct','constant_mape_pct','transfer_mape_pct'):
        assert actual[k]==pytest.approx(expected[k],abs=.015)
    for k,v in expected['window_mape_pct'].items():
        assert actual['window_mape_pct'][k]==pytest.approx(v,abs=.015)
    def compare(a,b):
        assert a['test'] not in a['train']
        for k in ('linear_cp','boundary_equal_density_cp','constant_cp','reference_cp'):
            assert a[k]==pytest.approx(b[k],abs=.00015)
        for k in ('signed_error_pct','boundary_error_pct','constant_error_pct'):
            assert a[k]==pytest.approx(b[k],abs=.015)
    for key in ('pair','reverse'):
        compare(actual[key],expected[key])
    for key in ('folds','prior_session'):
        for a,b in zip(actual[key],expected[key],strict=True):
            compare(a,b)


@pytest.fixture
def evidence(lab):
    if not os.getenv('VS_HOLDOUT') or not os.getenv('VS_REPLAY_DIR'):
        pytest.skip('Requires local holdout and evidence directories.')
    kit=Path(os.environ['VS_HOLDOUT'])
    keys=[]
    for f,role in zip(sorted(Path(os.environ['VS_REPLAY_DIR']).iterdir()),
                      ['transfer','negative','air','water'],strict=True):
        reply=lab.post('/api/bench/import',params={'name':f.name,'role':role},content=f.read_bytes())
        assert reply.status_code==200,reply.text[:90]
        keys+=reply.json()['keys']
    assert len(set(keys))==len(keys)==10
    # Explicit historical comparison marker. Retain the original automated observation.
    assert lab.post('/api/bench/action',json=dict(action='review',key=keys[0],marker=47.6)).is_success
    response=lab.post('/api/bench/action',json=dict(action='create',name='Private water',keys=keys))
    assert response.status_code==200,response.text[:200]
    owner=response.json()['owner']
    m=lab.get('/api/bench/library').json()['models'][0]
    assert owner==m['id']
    return owner,m,keys,kit


def test_app_holdouts_and_export(lab,evidence):
    owner,m,keys,kit=evidence
    b=m['body']
    assert b['method']==water_linear.METHOD and b['fit_id']==water_linear.FIT_ID
    assert b['status']==water_linear.STATUS and not b['physical_validation'] and not b['default_enabled']
    assert b['water']['ids']==[keys[4],keys[7]]
    assert b['gain_cp_s']==pytest.approx(4.35462,abs=.00001)
    assert b['gain_cp_s']==pytest.approx(b['broader_gain_cp_s'])
    assert b['minimum_net_s_inv']>0
    assert b['points'][2]['window_s']==[49,89]
    assert all(x['original_decision']=='Excluded' for x in b['points'][3:])
    hist=b['checks'][0]
    check_scores(hist,json.loads((kit/'holdout_results.json').read_bytes()))
    assert hist['prior_assumption']['state']=='STALE'
    assert hist['prior_assumption']['assumed_c']==19.375
    q=dict(key=keys[7],owner=owner,question='Compare with water')
    result=lab.post('/api/bench/result',json=q).json()
    pred=result['prediction']
    assert pred['training_ids']==[keys[4]]
    assert pred['linear_cP']==hist['pair']['linear_cp']
    assert pred['gain_cp_s']!=b['gain_cp_s']
    assert result['verified_viscosity_cP'] is None
    cards=service.Tools(result,q['question']).call('estimate_viscosity')['facts']
    assert cards[0]['value']==pred['status'] and cards[1]['value']==round(pred['linear_cP'],6)
    saved=lab.get('/api/bench/export/'+result['id']).json()
    assert saved['experimental_profile']['checks']==b['checks']
    csv_row=next(csv.DictReader(io.StringIO(lab.get('/api/bench/export/'+result['id']+'?kind=csv').text)))
    assert float(csv_row['linear_cP'])==pred['linear_cP']
    assert csv_row['status']==water_linear.STATUS and float(csv_row['gain_cp_s'])==pred['gain_cp_s']
    for index in (1,3,8):
        assert lab.post('/api/bench/result',json=dict(q,key=keys[index])).json()['prediction']['status']=='WITHHELD'
    with storage.connect() as db:
        rows=[catalog.load(db,k) for k in keys]
    with pytest.raises(ValueError):
        model.build(rows+[rows[4]])
    with pytest.raises(ValueError):
        water_profile.score(b['air'],[rows[4]],rows[4],b['setup'])
    # Change scoring label without changing any sensor data. Verify the actual API refit.
    assert lab.post('/api/bench/action',json=dict(action='review',key=keys[7],manual=31.)).is_success
    changed=lab.post('/api/bench/result',json=q).json()
    assert changed['prediction']['linear_cP']==pred['linear_cP']
    assert changed['prediction']['scoring_reference_cP']!=pred['scoring_reference_cP']
    assert changed['experimental_profile']['gain_cp_s']!=b['gain_cp_s']
    assert changed['calibration']!=result['calibration']
    assert lab.get('/api/bench/export/'+result['id']).json()==saved
    catalog.change(owner,'rollback',m['active'])
    with storage.connect() as db:
        assert catalog.get_model(db,owner)['active']==m['active']


def test_unknown_new_identity(lab,evidence,tmp_path,monkeypatch):
    owner,m,keys,_=evidence
    b=m['body']
    artifact=lab.get('/api/bench/model/'+owner).content
    monkeypatch.setattr(storage,'HOME',tmp_path/'restored')
    storage.init()
    for _ in range(2):
        response=lab.post('/api/bench/import?name=model.vscal.json',content=artifact)
        assert response.json()==dict(owner=owner)
    lib=lab.get('/api/bench/library').json()
    assert len(lib['models'])==1 and len(lib['records'])==10
    assert lib['models'][0]['active']==m['active']
    # A test-only trace, with an independent resting segment.
    source=wave(d=.32,delay=6,length=25).decode().splitlines()
    for i in range(400):
        source[i+1]=f'{i},{i*10000},400,3400,4300,5,1'
    response=lab.post('/api/bench/import?name=unlabelled.csv',content='\n'.join(source).encode())
    key=response.json()['keys'][0]
    q=dict(key=key,owner=owner,density=817)
    out=lab.post('/api/bench/result',json=q).json()
    p=out['prediction']
    assert p['status']==water_linear.STATUS,p
    assert p['linear_cP']==pytest.approx(b['gain_cp_s']*(.32-b['air']['decay']),abs=.01)
    assert p['linear_cSt']==pytest.approx(1000*p['linear_cP']/817)
    row=out['trial']
    changed=dict(row,temperature_c=60.,reference_cp=20.,fluid='water')
    assert model.predict(b,changed)['linear_cP']==p['linear_cP']
    assert model.predict(b,row)['linear_cSt'] is None
    for bad in [dict(row,setup='other'),dict(row,raw_sha256=b['training'][0]['source']),
                dict(row,extraction='legacy'),dict(row,usable=False)]:
        assert model.predict(b,bad)['status']=='WITHHELD'
    weak=copy.deepcopy(row)
    weak['water_windows']['5']['decay_per_s']=b['air']['decay']+.0001
    assert model.predict(b,weak)['status']=='WITHHELD'


def test_contiguous_clock_and_validity():
    t=np.arange(2000)/100
    y=np.column_stack([np.sin(9*t),np.cos(9*t),np.sin(9*t+.3)])*np.exp(-.2*t[:,None])
    fresh=np.ones(len(t))
    assert xyz_fit.fit_xyz(t,y,fresh,release_s=1)['samples']==1200
    fresh[1000]=0
    with pytest.raises(ValueError):
        xyz_fit.fit_xyz(t,y,fresh,release_s=1)
    keep=fresh.astype(bool)
    with pytest.raises(ValueError):
        xyz_fit.fit_xyz(t[keep],y[keep],fresh[keep],release_s=1)
