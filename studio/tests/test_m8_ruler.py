"""M8.3C fixture vectors, disposable profiles and simulated readback only."""
import base64
import io
import json
from zipfile import ZipFile

import numpy as np
import pytest

from app import acquisition, library, reports, storage
from app.m3 import models, repository as repo, ruler, service
from test_m3_calibration import imported
from test_m8_geometry import measured

SENSOR=dict(configuration_matches=True,range_gauss=8,odr_hz=200,identity_verified=False)
TRAIN=[-35,-15,0,15,35]
HOLD=[-25,25]


@pytest.fixture
def sid(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path/'software-only')
    storage.init()
    return measured(odr='200')['id']


def points(sid,role,zs,**fields):
    d=imported(sid,zs,role)
    rows=json.loads(base64.b64decode(d['content']))
    for row in rows:row.update(fields)
    d['content']=base64.b64encode(repo.encode(rows).encode()).decode()
    return repo.import_data(d,True)


def approve(v):
    return service.approve(dict(revision=v['id'],setup=v['setup'],approve=True))


@pytest.fixture
def revision(sid):
    points(sid,'training',TRAIN)
    points(sid,'holdout',HOLD)
    v=service.build(sid,'ruler')
    approve(v)
    return v


def lookup(sid,v,z,**options):
    return service.operation('position',dict(setup=sid,revision=v['id'],xyz=[20*z,-2*z,3*z],**options))


@pytest.mark.parametrize('change',[dict(sensor_mm=5),dict(sensor_axis='down'),dict(magnet='changed'),
    dict(range='2 G'),dict(odr='100'),dict(vessel_mm=96),dict(mount='remount'),dict(evidence='different background')])
def test_no_cross_setup_even_if_approval_mislinked(sid,revision,change):
    other=measured(**{'odr':'200',**change})['id']
    assert sid!=other
    with storage.connect() as db:
        db.execute('INSERT INTO cal_approvals(setup,method,revision,created) VALUES(?,?,?,?)',
                   (other,'ruler',revision['id'],storage.now()))
    with pytest.raises(ValueError,match='another setup'):lookup(other,revision,1)


def test_session_partition_no_cherry_picking_or_silent_rollback(sid,revision):
    points(sid,'training',TRAIN,date='2026-12-13')
    points(sid,'training',TRAIN,session='second bench')
    groups=ruler.sessions(repo.records(sid,'point'))
    assert len(groups)==3
    with pytest.raises(ValueError,match='one dated'):service.build(sid,'ruler')
    other=next(g for g in groups if g['date']=='2026-12-13')
    second=service.operation('build',dict(setup=sid,method='ruler',training_session=other['id']))
    assert not set(second['training'])&set(revision['training'])
    assert second['held']==revision['held'] and len(second['training'])==5
    assert second['ruler_scope']['dimensions']['vessel_mm']==100
    assert second['ruler_scope']['training_session']['date']=='2026-12-13'
    approve(second)
    with pytest.raises(ValueError,match='current approved'):lookup(sid,revision,3)
    approve(revision)
    assert lookup(sid,revision,-7)['z_mm']==pytest.approx(-7,abs=1e-4)
    points(sid,'validation',[7],session='later challenge',bx_raw=4000)
    with pytest.raises(ValueError,match='evidence changed'):lookup(sid,revision,3)
    assert not service.build(sid,'ruler',other['id'])['metrics']['passed']


@pytest.mark.parametrize('metadata',[dict(setup_id='rig-other'),dict(range='2 G'),dict(sensor_mm=1),
                                      dict(magnet='old'),dict(firmware='4.5'),dict(revision='archive')])
def test_conflicting_row_rolls_back(sid,metadata):
    with pytest.raises(ValueError):points(sid,'training',TRAIN,**metadata)
    assert repo.records(sid)==[]


def test_source_cannot_be_reassigned_or_override_readback(sid):
    other=measured(odr='200',magnet='changed')['id']
    d=imported(sid,TRAIN,'training')
    repo.import_data(d,True)
    with pytest.raises(ValueError,match='another setup'):repo.import_data(dict(d,setup=other),True)
    wrapper=dict(range_gauss=2,odr_hz=200,rows=json.loads(base64.b64decode(d['content'])))
    d['content']=base64.b64encode(repo.encode(wrapper).encode()).decode()
    with pytest.raises(ValueError,match='range_gauss'):repo.import_data(d,True)
    assert not repo.records(other)


def test_legacy_and_transformed_positions_are_separate(sid,revision):
    snapshot=library.profile('historic-v6')
    assert len(snapshot['anchors'])==7
    assert library.solve(None,[-2734,1591.6,-4852.5])['z_mm'] is None
    assert library.solve('historic-v6',[-2734,1591.6,-4852.5])['measurement_eligible'] is False
    with pytest.raises(ValueError):storage.create_experiment(dict(kind='air',density=1000,name='test',method='displacement'))
    with storage.connect() as db:
        repo.save(db,sid,'point','training','verified historical transformation','old',dict(z=22),b'old')
    assert service.build(sid,'ruler')['id']==revision['id']
    assert library.profile('historic-v6')==snapshot
    old=service.version(revision['id'])
    old.pop('ruler_scope')
    with pytest.raises(ValueError,match='Rebuild'):service.valid_now(old)


@pytest.mark.parametrize('fault',['raw','record'])
def test_lost_evidence_blocks_reuse(sid,revision,fault):
    with storage.connect() as db:
        if fault=='raw':
            db.execute("UPDATE cal_files SET raw=X'00'")
        else:
            db.execute("UPDATE cal_records SET body=json_set(body,'$.z',-10) WHERE kind='point'")
    with pytest.raises(ValueError):lookup(sid,revision,0)


@pytest.mark.parametrize('bad',[dict(session=' SOFTWARE FIXTURE TRAINING '),dict(z_u_mm=3),
                                dict(sd_bx=60),dict(by_raw=3000),dict(bz_raw=19000)])
def test_failed_holdouts_block_approval(sid,bad):
    points(sid,'training',TRAIN)
    points(sid,'holdout',HOLD,**bad)
    v=service.build(sid,'ruler')
    assert not v['metrics']['passed'] and not v['model']['applicable_mm']
    with pytest.raises(ValueError):approve(v)


def test_inverse_sensitivity_uncertainty_and_extrapolation(sid,revision):
    result=lookup(sid,revision,5)
    assert result['inverse_reliable'] and result['applicable_mm']==HOLD
    assert result['uncertainty_mm']==pytest.approx(np.sqrt(.03))
    assert result['noise_u_mm']==pytest.approx(1/np.linalg.norm([10,-1,3]))
    assert revision['model']['measured_mm']==[-35,35]
    for z in (-36,-26,26,36):
        with pytest.raises(ValueError,match='Extrapolation'):lookup(sid,revision,z)
    for z,accepted in [(25,True),(25.001,False),(-25.001,False)]:
        assert bool(models.trajectory(revision['model'],[(0,0,20*z,-2*z,3*z)]))==accepted
    with pytest.raises(ValueError):service.operation('position',dict(setup=sid,xyz=[0,0,0]))
    with pytest.raises(ValueError):lookup(sid,revision,0,live=True)
    model=dict(revision['model'],selected='pchip',xyz=[[x,0,0] for x in [-200,-5,0,5,200]])
    assert models.minimum_sensitivity(model,-25,25)<.5


def test_live_readback_and_source_guards(sid,revision,monkeypatch):
    state=dict(connected=True,demo=False,sensor_state='ready',status_stale=False,
               identity=dict(firmware='5.1',magnetometer=SENSOR),device=dict(xyz=[100,-10,15]))
    monkeypatch.setattr(service.DEVICE,'state',lambda:state)
    assert lookup(sid,revision,0,live=True)['z_mm']==pytest.approx(5,abs=1e-4)
    state['demo']=True
    with pytest.raises(ValueError):lookup(sid,revision,0,live=True)
    for cfg in (None,dict(SENSOR,odr_hz=100),dict(SENSOR,configuration_matches=False),dict(SENSOR,range_gauss=2)):
        snap=dict(source='physical',firmware='5.1',magnetometer=cfg)
        monkeypatch.setattr(service.DEVICE,'snapshot',lambda n:snap)
        with pytest.raises(ValueError):service.capture_point(dict(setup=sid,z=-1,role='training',session='test',uncertainty=.1))


def capture():
    t=np.maximum(0,(np.arange(1200)-80)/100)
    z=14*np.exp(-.65*t)*np.cos(8.5*t)
    rows=[(i,10000*i,round(20*q),round(-2*q),round(3*q),5,1) for i,q in enumerate(z)]
    meta=dict(capture_id=1,count=len(rows),stretch_mm=14,eq=[0,0,0],held=[280,-28,42],onset=83,
              eq_sd=[1]*3,held_sd=[1]*3,magnetometer=SENSOR,reason='COMPLETE',temp_start=25,temp_end=25)
    return meta,rows


def sample(sid,**kwargs):
    spec=dict(kind='unknown',density=998,name='Software only',apparatus=sid,method='displacement',release_mm=14)
    return storage.get_experiment(storage.create_experiment({**spec,**kwargs})['id'])


def test_direct_damping_and_frequency_without_ruler(sid):
    meta,rows=capture()
    e=sample(sid,method='direct')
    acquisition.bind_condition(e,'physical','5.1')
    f,_,_,_=acquisition.analyze(e,meta,rows,'physical')
    assert f['period_s']>0 and f['magnetic_decay_index_per_s']>0 and f['motion_basis']=='direct magnetic'
    assert not {'peak_velocity_m_s','distance_chart','ruler'}&f.keys()


def test_pinned_run_and_report(sid,revision):
    with pytest.raises(ValueError):sample(sid)
    with pytest.raises(ValueError):sample(sid,ruler_revision=revision['id'],release_mm=30)
    e=sample(sid,ruler_revision=revision['id'])
    for source,fw,cfg in [('demo','5.1',SENSOR),('physical','5.0',SENSOR),('physical','5.1',None)]:
        with pytest.raises(ValueError):acquisition.bind_condition(e,source,fw,cfg)
    acquisition.bind_condition(e,'physical','5.1',SENSOR)
    meta,rows=capture()
    f,a,accepted,reason=acquisition.analyze(e,meta,rows,'physical')
    assert f['ruler']['revision']==revision['id'] and f['distance_chart'][0][1]==pytest.approx(14,abs=.02)
    assert f['calibrated_z_peak_to_peak_mm']>20 and 0<f['peak_velocity_m_s']<.12
    storage.save_trial(e['id'],'physical',meta,rows,f,a,accepted,reason)
    with ZipFile(io.BytesIO(),'w') as archive:
        reports.write_reports(archive,reports.experiment_report(e['id']))
        html=archive.read('report.html').decode()
        assert revision['id'] in html and 'uncertainty screen' in html
    rows[900]=(900,9002000,*rows[900][2:])
    f=acquisition.analyze(e,meta,rows,'physical')[0]
    assert 'ruler' in f and 'peak_velocity_m_s' not in f


@pytest.mark.parametrize('fault',['background','off_path','extrapolation','unbound','missing','session','settings','approval'])
def test_no_partial_tracking_with_bad_scope_or_field(sid,revision,fault):
    e=sample(sid,ruler_revision=revision['id'])
    acquisition.bind_condition(e,'physical','5.1',SENSOR)
    meta,rows=capture()
    if fault=='background':meta['eq']=[100,-10,15]
    if fault=='off_path':rows[900]=(900,9000000,0,1000,0,1,1)
    if fault=='extrapolation':rows[900]=(900,9000000,520,-52,78,1,1)
    if fault=='missing':rows[900]=(900,9000000,0,0,0,0,0)
    if fault=='unbound':meta['unbound']=True
    if fault=='session':e['metadata']['condition']['ruler_session']='another session'
    if fault=='settings':meta['magnetometer']=dict(SENSOR,range_gauss=2)
    if fault=='approval':
        points(sid,'training',[-8])
        approve(service.build(sid,'ruler'))
    f=acquisition.analyze(e,meta,rows,'physical')[0]
    assert f['fatal'] and f['distance_mode_status']=='UNVALIDATED'
    assert not {'ruler','calibrated_z_peak_to_peak_mm','distance_chart','peak_velocity_m_s'}&f.keys()
