"""M8.6B synthetic bank support, isolation and read-only replay checks."""
from collections import OrderedDict
import json
import zipfile

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app import twin, twin_api, twin_bank as bank
from app.server import app
from app.vector_field import Dipole
from test_m4_twin import await_job
from test_m8_geometry import measured, profile


def forbidden(*args,**kwargs):
    pytest.fail('Do not integrate or use legacy magnetic waves when projecting the bank.')


@pytest.fixture
def no_forward(monkeypatch):
    monkeypatch.setattr(twin.forward,'simulate_with_memory',forbidden)
    for name in ('bank','curves','design'):
        monkeypatch.setattr(twin.virtual,name,forbidden)


def test_verified_archive_reprojects_signed_path_at_two_poses(no_forward):
    source=bank.banks.directory()/bank.ORIGIN['archive']
    before=bank.virtual.filehash(source)
    b,profiles=bank.bank()
    assert 'magnetic' not in b and 're' not in b
    assert all(not a.flags.writeable for a in b.values())
    assert bank.virtual.filehash(bank.PROFILE_FILE)==bank.PROFILE_SHA
    assert len(profiles)==18 and profiles[0]['profile_id']=='138'
    assert b['displacement'].shape==(18,6,7,81,161)
    path=12.*b['displacement'][0,1,2,16].astype(float)
    assert path[0]==12 and path.min()<0
    observed=[]
    for offset in (0,23):
        c=twin.config(dict(rho=900,stroke_mm=12,sensor_mm=offset,angle=15))
        model=Dipole(c)
        grid,mu,pred,info=bank.lookup(c,model)
        assert pred.shape==(18,81,161) and info['profile_ids']==b['profiles'].tolist()
        assert info['interpolation_rho_kg_m3_stroke_mm_weight']==[[900.,12.,1.]]
        assert mu[0]==.35 and mu[-1]==15000
        np.testing.assert_array_equal(grid,np.arange(161)/20)
        xyz=twin.observe_trajectory(grid,path,c,faults=False)['normalized_xyz']
        np.testing.assert_allclose(pred[0,16],xyz@model.chord,atol=1e-13)
        observed.append(pred[0,16])
    assert not np.allclose(*observed)
    np.testing.assert_array_equal(12.*b['displacement'][0,1,2,16].astype(float),path)
    assert before==bank.virtual.filehash(source)
    print('Unchanged archive SHA-256',before,'verified member',bank.WAVE_SHA)
    print('Synthetic profile 138, changed chord response at 0.05 s',*[v[1] for v in observed])


def test_interpolate_signed_motion_before_field(no_forward):
    b,_=bank.bank()
    c=twin.config(dict(rho=1000,stroke_mm=9,magnetic=dict(moment_am2=.02)))
    model=Dipole(c)
    grid,_,pred,info=bank.lookup(c,model)
    assert len(info['interpolation_rho_kg_m3_stroke_mm_weight'])==4
    x=9*b['displacement'][0,1:3,1:3,20].astype(float).mean(axis=(0,1))
    z=twin.observe_trajectory(grid,x,c,faults=False)
    np.testing.assert_allclose(pred[0,20],z['normalized_xyz']@model.chord,atol=1e-13)
    # Centred upward dipole gives a positive-release normalized inverse-cube response.
    exact=((68-x)**-3-68.**-3)/(59.**-3-68.**-3)
    np.testing.assert_allclose(pred[0,20],exact,atol=1e-12)


@pytest.mark.parametrize('settings,reason',[
    (dict(rho=699),'kg/m³'),(dict(rho=1601),'kg/m³'),(dict(stroke_mm=2),'mm'),
    (dict(cp=.3),'cP'),(dict(cp=15001),'cP'),(dict(law='stokes'),'finite-Re')])
def test_no_extrapolation_or_unverified_law(no_forward,settings,reason):
    c=twin.config(settings)
    with pytest.raises(ValueError,match=reason):
        bank.lookup(c,Dipole(c))


@pytest.mark.parametrize('change',[dict(geometry_version='unknown'),dict(coordinate='positive up')])
def test_no_inferred_coordinate_conversion(no_forward,change):
    c=dict(twin.config({}),**change)
    with pytest.raises(ValueError,match='coordinate'):
        bank.lookup(c,Dipole(c))


def test_side_clearance_filters_only_incompatible_profiles(no_forward):
    c=twin.config(dict(sensor_mount='side',sensor_mm=45,sensor_z_mm=4))
    _,_,pred,support=bank.lookup(c,Dipole(c))
    assert pred.shape[0]==4 and len(support['excluded'])==14
    _,profiles=bank.bank()
    for p in profiles:
        assert (int(p['profile_id']) in support['profile_ids'])==(1000*float(p['vessel_radius_m'])<45)
    print('Synthetic side sensor at 45 mm, compatible IDs',support['profile_ids'])


def test_planner_same_profile_set_and_pose_specific_screen(no_forward):
    plan=twin_api.plan(dict(depth_mm=44))
    assert plan['bank_support']['origin']=='synthetic' and not plan['bank_support']['qualified']
    assert plan['recommended']==plan['candidates'][0]
    shared={tuple(row['profile_ids']) for row in plan['candidates']}
    assert len(shared)==1 and 0<len(next(iter(shared)))<18
    assert {row['stroke_mm'] for row in plan['candidates']}=={6,12,20,30}
    shifted=twin_api.plan(dict(depth_mm=44,sensor_mm=19))
    assert plan['candidates'][0]['information_gain_nats']!=shifted['candidates'][0]['information_gain_nats']
    screened=twin_api.plan(dict(magnetic=dict(moment_am2=.01,limit_ut=15)))
    assert screened['skipped'] and all('limit' in item['reason'] for item in screened['skipped'])
    assert all(row['stroke_mm']<20 for row in screened['candidates'])
    print('Common profile count',len(next(iter(shared))),'screened',screened['skipped'])


def test_no_setup_match_withholds_only_bank_outputs(profile):
    c=twin.config(dict(setup=measured()['id'],seconds=8,compare='none'))
    r=twin.run(c,lambda *a:None)
    assert r['losses'] is None and 'saved setup' in r['bank_note']
    assert r['bank_support']['status']=='withheld' and r['series'] and not r['bank_support']['qualified']
    with TestClient(app) as client:
        plan=client.post('/api/twin/plan',json=c).json()
        assert plan['recommended'] is None and plan['bank_support']['status']=='withheld'
        assert plan['candidates'] and all(set(row)=={'stroke_mm','reason'} and
            'saved setup' in row['reason'] and 0<row['stroke_mm']<c['available_mm'] for row in plan['candidates'])


@pytest.mark.parametrize('case',['metadata','unknown','missing','damaged','wrong_member'])
def test_unrecognized_or_changed_sources_are_refused(tmp_path,monkeypatch,case):
    if case=='metadata':
        changed=tmp_path/'profiles.csv'
        changed.write_bytes(bank.PROFILE_FILE.read_bytes()+b'\n')
        monkeypatch.setattr(bank,'PROFILE_FILE',changed)
    elif case=='unknown':
        monkeypatch.setattr(bank.virtual,'ORIGIN',bank.banks.ORIGINS['current/inverse_ensemble.npz'])
    else:
        monkeypatch.setenv('VIBRASENSE_RESEARCH_DIR',str(tmp_path))
        path=tmp_path/bank.ORIGIN['archive']
        if case=='damaged':
            path.write_bytes(b'changed')
        elif case=='wrong_member':
            with zipfile.ZipFile(path,'w') as z:
                z.writestr(bank.ORIGIN['member'],b'normalized magnetic response only')
    with pytest.raises(ValueError,match='geometry checksum|Unrecognized bank|Missing wave bank|Cannot verify|Unexpected wave bank'):
        bank.bank()


def test_job_provenance_and_source_aware_result_cache(profile,tmp_path,monkeypatch):
    monkeypatch.setattr(twin_api,'_cache',OrderedDict())
    monkeypatch.setattr(twin_api,'_jobs',OrderedDict())
    params=dict(seconds=8,fs=50,compare='none',gaps=.04)
    with TestClient(app) as client:
        def run():
            job=client.post('/api/twin',json=params).json()['id']
            state=await_job(client,job)
            assert state['status']=='done',state
            url='/api/twin/'+job
            result=client.get(url+'/result').json()
            report=client.get(url+'/export/json').json()
            assert result['bank_support']==report['bank_support']
            return result,report
        initial,report=run()
        s=report['bank_support']
        assert s['status']=='projected' and s['origin']=='synthetic' and not s['qualified']
        assert s['expected_source']['sha256']==report['bank_sha256']==bank.WAVE_SHA
        assert s['profiles_sha256']==bank.PROFILE_SHA
        assert 'Excluded' in s['magnetic'] and 'Excluded' in s['features']
        assert set(s['closest_profile_ids'])<=set(s['profile_ids']) and len(s['closest_profile_ids'])==81
        assert 0<initial['losses']['valid_ticks']<s['samples']==161
        json.dumps(report,allow_nan=False)
        monkeypatch.setenv('VIBRASENSE_RESEARCH_DIR',str(tmp_path/'missing'))
        monkeypatch.setattr(twin.forward,'simulate_with_memory',forbidden)
        withheld,report=run()
        assert withheld['losses'] is None and report['bank_sha256'] is None
        assert withheld['bank_support']['status']=='withheld' and 'Missing' in withheld['bank_note']
        assert initial['series']==withheld['series']
