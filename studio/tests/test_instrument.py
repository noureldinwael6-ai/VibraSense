"""Deterministic local software acceptance tests. NOT physical ESP32 acceptance."""
from __future__ import annotations
import os,tempfile,math,zipfile,json,time,statistics,pathlib,sys
os.environ['VIBRASENSE_DATA_DIR']=tempfile.mkdtemp(prefix='vs7_test_')
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import pytest
from fastapi.testclient import TestClient
from app.server import app
from app import storage,library,science,physics
from app.device import DEVICE
client=TestClient(app)


def test_app_and_library_preserved():
    assert client.get('/').status_code==200
    assert client.get('/web/styles.css').status_code==200
    assert client.get('/web/app.js').status_code==200
    h=client.get('/api/health').json()
    assert h['version']=='7.1'
    ds=client.get('/api/calibration/datasets').json()
    assert len(ds)>=44
    assert len([d for d in ds if d['category']=='measured'])>=4
    profiles=client.get('/api/calibration/profiles').json()
    anchor=next(p for p in profiles if p['id']=='historic-v6')
    assert anchor['anchors_count']==7
    assert anchor['verified']==0
    assert anchor['anchors'][0]['z']==90


def test_original_measured_sessions_not_mixed():
    ds=client.get('/api/calibration/datasets').json()
    test_sets={v:next(a for a in ds if v in a['title']) for v in ('Historical v4.2','Historical v7','Z-Stable v6')}
    assert [d['rows'] for d in test_sets.values()]==[40,111,7]
    v=library.measured_vectors(test_sets['Z-Stable v6']['id'])
    assert len(v)==7
    pos=client.get('/api/calibration/position',params={'bx':-2734,'by':1591.6,'bz':-4852.5,'pid':'historic-v6'}).json()
    assert pos['z_mm']==pytest.approx(100,abs=0.5)
    assert not pos['verified']
    # Sources with nonoverlapping geometry never get silently merged.
    c=client.post('/api/calibration/compare',json={'first':test_sets['Historical v4.2']['id'],'second':test_sets['Historical v7']['id']}).json()
    assert c['can_merge_automatically'] is False
    assert client.get('/api/calibration/profiles').json()[0]['anchors_count']==7


def test_compatibility_ranks_old_sets_without_modifying_any_calibration():
    before=client.get('/api/calibration/profiles').json()
    found=client.post('/api/calibration/compatibility',json={'z_mm':100,'xyz':[-2734,1591.6,-4852.5],'sd':[10,10,12]})
    assert found.status_code==200,found.text
    result=found.json();assert result['evaluated_independent_source_files']>=2
    anchor=next(x for x in result['ranked_sources'] if 'v6' in x['name'].lower())
    assert anchor['disagreement_counts']==pytest.approx(0,abs=.01)
    assert client.get('/api/calibration/profiles').json()==before


def test_snapshot_and_five_demonstration_releases_do_not_become_physical_training():
    assert client.post('/api/connect',json={'port':'DEMO'}).status_code==200
    st=client.get('/api/status').json();assert st['demo'] is True
    snap=client.post('/api/sensor-snapshot',json={'n':6});assert snap.status_code==200,snap.text
    assert snap.json()['n']==6
    r=client.post('/api/experiments',json={'kind':'unknown','name':'Illustrative fluid','fluid':'Unknown','density':1000,'method':'direct','target_trials':5,'release_mm':35})
    assert r.status_code==200,r.text
    eid=r.json()['id'];tidset=set()
    for i in range(5):
        assert client.post('/api/reference',json={'step':'EQ'}).status_code==200
        assert client.post('/api/reference',json={'step':'STRETCH','stretch_mm':35}).status_code==200
        armed=client.post('/api/capture',json={'experiment_id':eid})
        assert armed.status_code==200,armed.text
        deadline=time.monotonic()+25
        while time.monotonic()<deadline:
            state=client.get('/api/status').json()
            if state['phase']=='capture_failed':raise AssertionError(state['last_error'])
            if state['last_trial'] and state['last_trial'] not in tidset:
                tidset.add(state['last_trial']);break
            time.sleep(.15)
        else:raise AssertionError('Capture worker stalled')
    res=client.get('/api/experiments/'+eid).json()
    assert len(res['trials'])==5
    assert res['attempts']==5
    assert res['accepted']==0 # simulated data excluded from measured acceptance
    assert all(t['source']=='demo' for t in res['trials'])
    assert all(t['features']['frequency_hz']>0 for t in res['trials'])
    assert all(math.isfinite(t['features']['frequency_hz']) for t in res['trials'])
    for t in res['trials']:
        rr=client.get('/api/trials/'+t['id']+'/raw');assert rr.status_code==200
        assert b'index,t_us,bx,by,bz' in rr.content[:120]
    z=client.get('/api/experiments/'+eid+'/export');assert z.status_code==200
    import io
    with zipfile.ZipFile(io.BytesIO(z.content)) as a:assert 'experiment_summary.json' in a.namelist()
    r=client.post('/api/infer',json={'experiment_id':eid}).json()
    assert r['status']=='INSUFFICIENT_TRIALS'
    assert 'dynamic_viscosity_cP' not in r
    assert client.post('/api/approved-lcd-result',json={'experiment_id':eid}).status_code==400
    DEVICE.disconnect()


def test_measured_position_cannot_be_activated_by_training_points_only():
    p=library.profile('historic-v6')
    assert not p['verified']
    x=client.post('/api/calibration/point',json={'profile_id':p['id'],'z_mm':115,'xyz':[-2650,1562,-3900],'sd':[5,6,5], 'role':'candidate','geometry':p['geometry']})
    assert x.status_code==200,x.text
    trial=client.post('/api/calibration/revision',json={'profile_id':p['id'],'point_ids':[x.json()['id']]})
    assert trial.status_code==200,trial.text
    newer=trial.json()
    assert newer['anchors_count']==8
    assert library.profile('historic-v6')['anchors_count']==7
    assert client.post('/api/calibration/activate',json={'profile_id':newer['id'],'ack_geometry':True}).status_code==400


def test_simulation_physics_and_model_cannot_fake_validation():
    r=client.post('/api/simulate',json={'k':7,'mass_kg':.085,'radius_mm':15,'density':1000,'mu_cp':30,'amplitude_mm':35,'seconds':10})
    assert r.status_code==200,r.text
    d=r.json();assert d['source']=='PHYSICS_SIMULATION_ONLY'
    assert d['parameters']['k_N_m']==7
    assert len(d['series'])>=500
    e=[s[4] for s in d['series']]
    assert min(e)>=-1e-10
    assert e[-1]<e[0]
    assert d['parameters']['mu_cP']==pytest.approx(30)
    assert client.post('/api/fluid-models/train',json={'apparatus':'prototype-1'}).status_code==400
    assert client.get('/api/fluid-models').json()==[]


def test_bad_inputs_rejected():
    assert client.post('/api/experiments',json={'kind':'unknown','name':'Bad','density':-1}).status_code==400
    assert client.post('/api/calibration/compatibility',json={'z_mm':150,'xyz':[1,2]}).status_code==400
    assert client.post('/api/simulate',json={'k':-7}).status_code==400
    assert client.post('/api/connect',json={'port':''}).status_code==400


def test_source_immutable_and_user_storage_outside_release():
    root=pathlib.Path(__file__).resolve().parents[1]
    assert storage.HOME!=root
    for a in ['Legacy_VibraSense_Application.zip','VibraSense6_Original_Unmodified.zip','Original_Calibration_and_Research.zip']:
        with zipfile.ZipFile(root/'archives'/a) as z:assert z.testzip() is None
    assert (root/'firmware'/'VibraSense7'/'VibraSense7.ino').is_file()
    assert not (root/'.venv').exists()
