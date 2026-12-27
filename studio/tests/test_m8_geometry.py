"""M8.3A software fixtures. No hardware or physical accuracy inference."""
import io
import json
import math
from zipfile import ZipFile

import numpy as np
import pytest

from app import geometry, recording_workflow, reports, storage, twin, twin_api
from app.m3 import repository as repo, service, virtual
from test_m3_calibration import geometry as legacy, imported
from test_m8_sensor import rig, KEY


def measured(**changes):
    fields=legacy()
    del fields['gap_mm']
    fields.update(bottom_mm=3,sensor_height_mm=5,sensor_mm=0,magnet_offset_mm=2,
                  magnet_axis='up',sensor_axis='up',angle=0)
    return repo.measured_setup({**fields,**changes})


@pytest.fixture
def profile(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    storage.init()
    yield
    virtual.mapped.cache_clear()


@pytest.mark.parametrize('offset',[0,6])
def test_measured_bottom_pose_locked_and_signed(profile,offset):
    rig=measured(sensor_mm=offset)
    p=rig['placement']
    assert p['sensor_mount']=='bottom' and p['sensor_z_mm']==-63 and p['axial_mm']==61
    assert p['equilibrium_distance_mm']==pytest.approx(math.hypot(offset,61))
    assert p['available_mm']==pytest.approx(39.8)
    c=twin.config(dict(setup=rig['id'],sensor_mount='side',sensor_mm=400,stroke_mm=12))
    assert all(c[k]==v for k,v in p.items())
    assert (c['negative_hold_mm'],c['positive_hold_mm'])==(-12,12)
    assert c['minimum_clearance_mm']==pytest.approx(27.8)
    assert twin.config(c)==c
    xyz,valid=twin.sensor(np.array([-.012,0,.012]),c,False)
    assert valid.all() and not xyz[1].any() and xyz[0,2]<0<xyz[2,2]
    assert np.linalg.norm(xyz[2])==pytest.approx(1)
    assert bool(xyz[2,0])==bool(offset)
    assert twin_api.options()['setups'][0]['geometry']['sensor_mm']==offset


def test_illustrative_center_and_field_orientation():
    c=twin.config({})
    assert c['sensor_mount']=='bottom' and c['sensor_mm']==0
    assert c['axial_mm']==c['fill_mm']-c['depth_mm']+c['bottom_mm']+c['sensor_height_mm']
    def response(**change):
        return twin.sensor(np.array([-.01,.01]),twin.config(dict(sensor_mm=6,**change)),False)[0]
    a=response()
    np.testing.assert_allclose(response(magnet_axis='down'),-a)
    np.testing.assert_allclose(response(sensor_axis='down'),a*[1,1,-1])
    np.testing.assert_allclose(response(angle=90)[:,1],a[:,0])
    np.testing.assert_allclose(response(angle=90)[:,0],0,atol=1e-12)


@pytest.mark.parametrize('change',[
    {'sensor_height_mm':-1},{'bottom_mm':0},{'sensor_mm':-1},{'sensor_mm':float('nan')},
    {'magnet_axis':'unknown'},{'sensor_axis':None},{'angle':None},{'magnet_offset_mm':54},
    {'sensor_mount':'side','sensor_z_mm':4,'sensor_mm':50},{'sensor_mount':'overhead'},
])
def test_invalid_physical_setup_rejected(profile,change):
    with pytest.raises(ValueError):
        measured(**change)
    assert not twin_api.options()['setups']


def test_missing_measurement_never_uses_example_values(profile):
    for field in ('bottom_mm','sensor_height_mm','sensor_mm','magnet_offset_mm'):
        with pytest.raises(ValueError):
            measured(**{field:None})
    assert measured(sensor_height_mm=0)['placement']['sensor_z_mm']==-58


def test_asymmetric_clearance_controls_planning_and_ruler(profile):
    rig=measured(magnet_offset_mm=38)
    p=rig['placement']
    assert p['up_limit_mm']==pytest.approx(39.8)
    assert p['down_limit_mm']==pytest.approx(14.8)
    assert geometry.ruler_position(rig,-30)==-30
    with pytest.raises(ValueError):geometry.ruler_position(rig,15)
    with pytest.raises(ValueError):twin.config(dict(setup=rig['id'],stroke_mm=15))
    plan=twin_api.plan(dict(setup=rig['id'],stroke_mm=10))
    assert plan['candidates'] and all(0<r['stroke_mm']<14.8 for r in plan['candidates'])


def test_side_and_legacy_rigs_remain_distinct(profile):
    old=repo.measured_setup(legacy())
    assert 'placement' not in old
    old_c=twin.config(dict(setup=old['id'],sensor_mm=60,sensor_z_mm=4))
    assert old_c['sensor_mount']=='side' and old_c['axial_mm']==-4
    assert geometry.ruler_position(old,150)==150
    with pytest.raises(ValueError):geometry.ruler_position(old,-1)
    side=measured(sensor_mount='side',sensor_mm=60,sensor_z_mm=4,magnet_offset_mm=0)
    assert side['placement']['bottom_mm'] is None
    assert len({old['id'],side['id'],measured()['id'],measured(sensor_mm=6)['id'],
                measured(sensor_axis='down')['id']})==5
    current=twin.config(dict(setup=side['id']))
    x=np.array([-.012,0,.012])
    np.testing.assert_allclose(twin.sensor(x,current)[0],twin.sensor(x,old_c)[0])
    assert repo.measured_setup(legacy())==old


def test_signed_ruler_import_and_live_guard(profile,monkeypatch):
    sid=measured()['id']
    repo.import_data(imported(sid,[-20,0,15],'training'),True)
    assert sorted(p['z'] for p in repo.records(sid,'point'))==[-20,0,15]
    with pytest.raises(ValueError):repo.import_data(imported(sid,[10,40],'validation'),True)
    assert len(repo.records(sid,'point'))==3
    monkeypatch.setattr(service.DEVICE,'snapshot',lambda *_:pytest.fail('Should reject before sampling'))
    with pytest.raises(ValueError):
        service.capture_point(dict(setup=sid,z=-40,role='training',session='test',uncertainty=.1))
    with pytest.raises(ValueError,match='origins'):
        service.historical(dict(setup=sid),True)


@pytest.mark.parametrize('mount',['bottom','side'])
def test_archived_identity_and_reports(profile,mount):
    rig=measured(sensor_mount=mount,sensor_mm=0 if mount=='bottom' else 60,sensor_z_mm=3)
    eid=storage.create_experiment(dict(kind='unknown',name='Software only',apparatus=rig['id'],
                                     density=990,temperature=25,release_mm=12,post_seconds=10))['id']
    snapshot=recording_workflow.snapshot(dict(experiment_id=eid))
    assert snapshot['placement']==rig['placement']
    assert snapshot['sensor_position']==('below_beaker' if mount=='bottom' else 'side')
    report=reports.experiment_report(eid)
    output=io.BytesIO()
    with ZipFile(output,'w') as z:reports.write_reports(z,report)
    with ZipFile(output) as z:
        assert json.loads(z.read('experiment_summary.json'))['completion']['placement']==rig['placement']
        assert (mount.capitalize()+' mount') in z.read('report.html').decode()
    assert not storage.list_trials(eid)


@pytest.mark.parametrize('planned,actual',[(40,10),(10,40)])
def test_clearance_pauses_cue_without_losing_recording(rig,planned,actual):
    from test_m8_workflow import sample, start, xyz, mark, add, stop
    setup=measured()
    eid=sample(apparatus=setup['id'],release_mm=planned)
    host,port,client=start(rig,eid,batch=[xyz(i) for i in range(100)])
    mark(client,'EQUILIBRIUM')
    add(host,port,100,2000)
    mark(client,'HOLD',side='positive',distance_mm=actual)
    assert not host.state()['raw']['cue_ready']
    assert client.post('/api/raw/mark',json=dict(**KEY,label='CUE')).status_code==400
    saved=stop(host)
    assert saved['rows']==200 and saved['workflow']['placement']==setup['placement']
    assert not saved['qualified']


def test_independent_profile_requires_matching_placement(profile):
    from dataclasses import replace
    from app.m2.inverse import Context
    from test_m2_analysis import synthetic
    setup=measured()
    capture=synthetic()
    metadata=dict(capture.meta,apparatus=setup['id'],condition={'apparatus':{'geometry':setup['id']}})
    fixture=replace(capture,origin='physical',meta_json=json.dumps(metadata))
    supplied=dict(setup,setup_id=setup['id'],placement=measured(sensor_mm=6)['placement'])
    with pytest.raises(ValueError,match='placement differs'):
        Context(fixture,supplied).mechanical
