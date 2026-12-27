"""Offline numerical, storage and integration tests. No USB or user profile."""
import csv
import io
import json
import math
import os
from pathlib import Path
import sqlite3
import zipfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import storage
from app.server import app
from app.bench import model, catalog, signal, service
from app.m5 import runtime


@pytest.fixture
def lab(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    storage.init()
    return TestClient(app)


def wave(d=.23,rate=100,noise=3,off=0,drift=0,length=24,delay=3,stale=False):
    rng=np.random.default_rng(482)
    stream=io.StringIO()
    f=csv.writer(stream)
    f.writerow('index t_us bx by bz qmc_status fresh_valid'.split())
    for i in range(int(length*rate)):
        t=i/rate
        u=t-delay
        z=7000*(1 if u<0 else math.exp(-u*d)*math.cos(2*math.pi*1.42*u))
        side=off*math.sin(2*math.pi*2.28*u) if u>0 else 0
        axes=np.array([400+.35*z+side,3400-.51*z,4300+z+drift*t])+rng.normal(0,noise,3)
        f.writerow([i,int(t*1e6),*np.rint(axes).astype(int),4 if stale else 5,1])
    return stream.getvalue().encode()


def meta():
    return dict(references=dict(eq=[400,3400,4300,4,5,6]),cue_s=1.5)


@pytest.mark.parametrize('hz',[80,100,125,200])
def test_rate_and_late_release(hz):
    r=signal.analyze(wave(rate=hz,delay=5,drift=12),meta(),'unknown')
    assert r['usable'] and 4.9<r['release_s']<5.2
    assert r['metrics']['overwrite_flags']==24*hz
    assert r['fit']['decay']==pytest.approx(.23,abs=.01)
    assert r['fit']['hz']==pytest.approx(1.42,abs=.01)


def test_rejections():
    assert signal.unwrap([4294967293,8,18]).tolist()==[0,11,21]
    with pytest.raises(ValueError):
        signal.unwrap([0,3,1])
    for raw in (wave(stale=True),wave(length=4),wave(noise=2500),wave(off=11500),
                wave().replace(b',5,1',b',3,1',1),wave().replace(b',5,1',b',5,2',700)):
        r=signal.analyze(raw,meta(),'unknown')
        assert not r['usable'],r['flags']
    assert not signal.stable(np.zeros((100,3)),np.zeros(3),np.ones(3))['ready']
    assert not signal.stable(np.arange(300).reshape(100,3),np.zeros(3),np.ones(3))['ready']
    assert not signal.analyze(wave(d=2),meta(),'unknown')['usable']


def test_synthetic_unlabelled_prediction():
    for t,mu in [(19,1.0266),(19.40625,1.01631),(20,1.00157)]:
        assert model.water(t)==pytest.approx(mu,abs=.00005)
    assert model.water(111) is None
    r=signal.analyze(wave(d=.33),meta(),'unknown')
    r['setup']='x'
    m=dict(air=dict(decay=.01),water=dict(cp=1.,density=1000,hz=1.42,decay=.21,sd=.001,by_interval={}),setup='x')
    assert model.predict(m,r)['linear_cSt'] is None
    p=model.predict(m,r,800)
    assert p['linear_cP']==pytest.approx(1.6,abs=.02)
    assert p['boundary_cP']==pytest.approx(3.2,abs=.04)
    assert p['linear_cSt']==pytest.approx(2,abs=.03)
    for bad in (0,-1,3000):
        assert model.predict(m,r,bad)['status']=='WITHHELD'
    assert model.predict(dict(m,setup='y'),r)['status']=='WITHHELD'
    r['fit']['decay']=.009
    assert model.predict(m,r)['status']=='WITHHELD'


def test_multiple_liquids():
    groups=[('a','s',.1,1),('a','s2',.11,1),('b','b',.2,2),('c','c',.4,4)]
    r=model.relation(groups,.01)
    assert r['supported'] and len(r['held_liquids'])==3 and len(r['held_sessions'])==2
    assert not model.relation(groups+[('d','s',.5,3)],.01)['supported']


def test_archives_and_migration(lab):
    data=io.BytesIO()
    with zipfile.ZipFile(data,'w') as z:
        z.writestr('../escape','bad')
    assert lab.post('/api/bench/import?name=test.zip',content=data.getvalue()).status_code==400
    catalog.reverse_names()
    with storage.connect() as db:
        for i,n in enumerate(['Water','water (2)',' ＷＡＴＥＲ  ','water']):
            db.execute('INSERT INTO fluid_models VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (str(i),str(i),'rig',n,'d','x','{}','{}','{}',0))
    catalog.migrate()
    with storage.connect() as db:
        assert [x[0] for x in db.execute('SELECT name FROM fluid_models ORDER BY id')]==['Water','water (2)','WATER (3)','water (4)']
        assert db.execute('SELECT COUNT(*) FROM bench_originals').fetchone()[0]==2
        assert catalog.suggest(db,' WATER ')=='WATER (5)'
    assert list(storage.HOME.glob('pre-names-*.sqlite3'))
    catalog.reverse_names()
    with storage.connect() as db:
        assert db.execute("SELECT name FROM fluid_models WHERE id='2'").fetchone()[0]==' ＷＡＴＥＲ  '
    catalog.migrate()


def test_real_replay_library_and_restart(lab,tmp_path,monkeypatch):
    source=os.getenv('VS_REPLAY_DIR')
    if not source:
        pytest.skip('Supply VS_REPLAY_DIR containing the private evidence.')
    keys=[]
    names=sorted(Path(source).iterdir())
    for i in range(2):
        seen=[]
        for p,role in zip(names,['transfer','negative','air','water'],strict=True):
            x=lab.post('/api/bench/import?name='+p.name+'&role='+role,content=p.read_bytes())
            assert x.status_code==200,x.text[:180]
            seen+=x.json()['keys']
        if not i:
            keys=seen
        assert keys==seen and len(set(keys))==10
    def create(n):
        return lab.post('/api/bench/action',json=dict(action='create',name=n,keys=keys))
    with ThreadPoolExecutor(2) as pool:
        a,b=pool.map(create,[' Spring   1 ','ＳＰＲＩＮＧ 1'])
    assert sorted([a.status_code,b.status_code])==[200,400]
    owner=(a if a.status_code==200 else b).json()['owner']
    for name in ('','  ','spring 1'):
        assert create(name).status_code==400
    storage.init()
    data=lab.get('/api/bench/library').json()
    assert len(data['records'])==10
    rows=data['records'][3:]
    assert sum(r['old_usable'] for r in rows)==2
    assert sum(r['usable'] for r in rows)==6
    assert sum(r['eligible'] for r in rows)==2
    m=data['models'][0]
    assert not m['body']['verified']
    for check in m['body']['holdouts']:
        assert check['key'] not in check['training']
    req=dict(key=keys[4],owner=owner,question='Compare with water')
    out=lab.post('/api/bench/result',json=req).json()
    assert out['verified_viscosity_cP'] is None
    assert out['prediction']['scope'].startswith('Held-out')
    saved=lab.get('/api/bench/export/'+out['id']).json()
    row=next(csv.DictReader(io.StringIO(lab.get('/api/bench/export/'+out['id']+'?kind=csv').text)))
    assert float(row['linear_cP'])==saved['prediction']['linear_cP']
    monkeypatch.setenv('VIBRASENSE_OFFLINE','1')
    q=dict(req,id=out['id'],question='Compare with water',consent=True)
    assert lab.post('/api/bench/assistant',json=q).json()['event']=='fallback'
    assert lab.post('/api/bench/assistant',json=dict(q,density=792)).status_code==409
    tools=service.Tools(out,'Explain this result')
    body=runtime.request_body(tools,tools.ident,'')
    assert 'raw.csv' not in str(body)
    with pytest.raises(ValueError):
        runtime.checked_calls(json.dumps(dict(result_id=tools.ident,tools=['invented'],value=1)),tools,tools.ident)
    catalog.save_model('',keys[2:],owner)
    catalog.change(owner,'rollback',m['active'])
    catalog.change(owner,'archive',None)
    assert lab.post('/api/bench/result',json=req).status_code==400
    catalog.change(owner,'restore',None)
    catalog.change(owner,'rename','Cold water')
    clone=catalog.save_model('Copy',keys,clone=True)
    with pytest.raises(ValueError):
        catalog.change(clone,'rename','cold  water')
    package=catalog.artifact(owner)
    monkeypatch.setattr(storage,'HOME',tmp_path/'fresh')
    storage.init()
    assert catalog.restore(package)==owner==catalog.restore(package)
    assert len(service.library()['models'])==1
    assert service.library()['models'][0]['active']==m['active']
