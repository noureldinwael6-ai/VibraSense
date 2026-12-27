"""M3 acceptance. All generated specimens and physical-path DB receipts below are disposable software fixtures."""
import base64
import json
import sys
import sqlite3
import uuid
from pathlib import Path

import numpy as np
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engines.mathlab import calibrate,forward
from app import acquisition,library,storage
from app.m3 import models,repository as repo,service,virtual


def geometry():
    return dict(name='Fixture apparatus',chip='QMC5883L',range='8 G',odr='100',firmware='5.1',magnet='fixture-N',
        orientation='vertical',mount='fixture',spring='fixture',evidence='SOFTWARE FIXTURE ONLY',mass_g=25,
        sphere_diameter_mm=20,vessel_mm=100,fill_mm=120,immersion_mm=65,gap_mm=45,clearance_mm=40,
        rod_length_mm=15,rod_diameter_mm=2,wet_magnet_radius_mm=2,mass_u_g=.1,length_u_mm=.1,temperature_u_C=.1,
        loads=[dict(direction=d,extension_mm=x,mass_g=x*7/9.80665) for x in (5,10,20) for d in ('loading','unloading')])


@pytest.fixture
def rig(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path/'disposable')
    storage.init()
    return repo.measured_setup(geometry())


def imported(sid,zs,role):
    rows=[dict(z_mm=z,bx_raw=20*z,by_raw=-2*z,bz_raw=3*z,sd_bx=2,sd_by=2,sd_bz=1,z_u_mm=.1,
               date='2026-12-12',session='software fixture '+role) for z in zs]
    return dict(setup=sid,format='json',filename='fixture.json',role=role,origin='measured',attest=True,
                reference='test-only operator fixture',content=base64.b64encode(repo.encode(rows).encode()).decode())


def test_archive_and_migration(rig):
    id=rig['id']
    storage.init()
    view=service.overview(id)
    assert len(view['historical'])==44 and view['property_specs']==444 and not view['versions']
    assert rig['k_Nm']==pytest.approx(7) and len(rig['fits'])==2
    for size,origin in [(41,'scalar survey'),(607,'mixed reconstructed path'),(156,'interpolated')]:
        assert any(r['rows']==size and r['origin']==origin for r in view['historical'])
    archived=next(m for m in library.CATALOG if m['rows']==7 and 'WORKING' in m['filename'])
    data=dict(setup=id,filename='renamed.csv',format='csv',content=base64.b64encode(library.archive_bytes(archived['id'])).decode(),
              origin='measured',role='training',attest=True)
    assert repo.import_data(data)['historical_match']
    repo.import_data(data,True)
    assert not repo.records(id,'point') and repo.records(id,'source')[0]['role']=='comparison'
    with storage.connect() as db:
        actual=db.execute('SELECT raw FROM cal_files WHERE hash=?',(archived['id'],)).fetchone()[0]
    assert actual==library.archive_bytes(archived['id'])
    assert len(virtual.catalog())==444
    assert service.operation('water',{'temperature':25})['reference_cP']==pytest.approx(.892739,rel=1e-5)
    with pytest.raises(ValueError):service.operation('water',{'temperature':58})


def test_safe_sqlite_and_synthetic(rig):
    with sqlite3.connect(':memory:') as db:
        db.execute('CREATE TABLE readings(x REAL)')
        db.execute('INSERT INTO readings VALUES(12)')
        db.execute('CREATE VIEW hidden AS SELECT * FROM readings')
        content=base64.b64encode(db.serialize()).decode()
    d=dict(setup=rig['id'],format='sqlite',content=content,filename='fixture.db',origin='synthetic',role='training')
    assert repo.import_data(d)['tables']==['readings']
    with pytest.raises(ValueError):repo.import_data(dict(d,table='hidden'),True)
    assert repo.import_data(dict(d,table='readings'),True)['rows']==1
    assert repo.records(rig['id'],'source')[0]['role']=='comparison'
    bad=imported(rig['id'],[95],'training')
    with pytest.raises(ValueError):repo.import_data(dict(bad,attest=False),True)
    assert not repo.records(rig['id'],'point')
    d=imported(rig['id'],[90,100],'training')
    repo.import_data(d,True)
    assert repo.import_data(d,True)['duplicate']
    with pytest.raises(ValueError):repo.import_data(dict(d,role='holdout'),True)


def test_ruler_revision_rollback_scope_and_bundle(rig):
    sid=rig['id']
    repo.import_data(imported(sid,[90,100,115,135,155],'training'),True)
    pending=service.build(sid,'ruler')
    assert not pending['metrics']['passed']
    with pytest.raises(ValueError):service.approve(dict(revision=pending['id'],setup=sid,approve=True))
    repo.import_data(imported(sid,[105,145],'holdout'),True)
    first=service.build(sid,'ruler')
    assert first['metrics']['passed'] and not service.active(sid)
    approve=lambda v:service.approve(dict(revision=v['id'],setup=sid,approve=True))
    approve(first)
    repo.import_data(imported(sid,[127],'training'),True)
    second=service.build(sid,'ruler')
    assert second['parent']==first['id'] and len(second['comparison']['previous_errors'])==2
    approve(second)
    approve(first)
    assert service.active(sid)['ruler']==first['id']
    assert service.operation('position',dict(setup=sid,xyz=[2400,-240,360]))['z_mm']==pytest.approx(120,abs=.01)
    with pytest.raises(ValueError):service.operation('position',dict(setup=sid,xyz=[4000,-400,600]))
    e=storage.create_experiment(dict(kind='unknown',name='fixture',density=998,apparatus=sid,method='displacement'))
    assert acquisition.bind_condition(storage.get_experiment(e['id']),'physical','5.1')['profile']=='m3/'+first['id']
    bundle=service.operation('export',dict(revision=second['id']))
    other=repo.measured_setup(dict(geometry(),magnet='different'))
    with pytest.raises(ValueError):service.archive_bundle(dict(setup=other['id'],bundle=bundle))
    service.archive_bundle(dict(setup=sid,bundle=bundle))
    assert service.active(sid)['ruler']==first['id']
    bundle['payload']['metrics']['passed']=False
    with pytest.raises(ValueError):service.archive_bundle(dict(setup=sid,bundle=bundle))
    with storage.connect() as db:db.execute('UPDATE apparatus SET k=3 WHERE id=?',(sid,))
    with pytest.raises(ValueError):approve(first)


def run_fixture(sid,fluid,x,role,kind='known',source='physical',day='2026-12-01',count=5,stroke=12):
    """Inject instrument-path software receipts in temp DB. Never read or write user experiments."""
    cp=2*np.exp(.055*x)
    d=dict(kind=kind,name='FIXTURE '+fluid,fluid=fluid,density=1000,density_uncertainty=.5,apparatus=sid,
           method='direct',target_trials=5,release_mm=stroke,reference_cp=cp,reference_source='fixture truth')
    e=storage.create_experiment(d)
    eid=e['id']
    acquisition.bind_condition(storage.get_experiment(eid),source,'5.1')
    for i in range(count):
        cid=uuid.uuid4().hex
        t=np.maximum(0,(np.arange(1120)-95)/100)
        y=np.exp(-t)*np.cos(2*np.pi*t/np.exp(.16*x))
        noise=np.random.default_rng(int(cid[:8],16)).integers(-1,2,len(t))
        raw=[(n,n*10000,int(1600*y[n])+int(noise[n]),int(300*y[n]),int(-240*y[n]),1,1) for n in range(len(t))]
        meta=dict(capture_id=cid,count=len(raw),stretch_mm=stroke,temp_start=25.,temp_end=25.,reason='COMPLETE',
                  eq=[0,0,0],held=[1600,300,-240],onset=95)
        f=dict(period_s=np.exp(.16*x),E5_signal_s=np.exp(.23*x),magnetic_decay_index_per_s=np.exp(.18*x+1)-1,
               sample_rate_hz=100.,measured_release_mm=stroke,fatal=[])
        storage.save_trial(eid,source,meta,raw,f,{'temperature_c':25.},True,'Software fixture only',cid)
    with storage.connect() as db:
        db.execute('UPDATE trials SET created=? WHERE experiment_id=?',(day+'T12:00:00Z',eid))
    registration=dict(setup=sid,experiment=eid,role=role,fluid=fluid,batch=fluid+' batch',source='fixture truth',
                      reference_T=25,u_cp=.003,truth_cp=cp)
    return eid,models.register_run(registration)


def test_multifluid_campaign(rig):
    sid=rig['id']
    for i,x in enumerate([-1.5,-.5,.5,1.5]):
        _,r=run_fixture(sid,'standard '+str(i),x,'training')
        assert r['eligible']==5
    demo,r=run_fixture(sid,'practice',0,'training',source='demo')
    assert r['eligible']==0 and r['archived']==5
    early=service.build(sid,'empirical')
    assert not early['metrics']['passed'] and len(early['training'])==4
    blind,_=run_fixture(sid,'blind A',-.25,'holdout','blind',day='2026-12-02')
    run_fixture(sid,'withheld B',.4,'holdout',day='2026-12-03')
    v=service.build(sid,'empirical')
    assert v['metrics']['passed'],v['metrics']
    assert len(v['held'])==2 and not set(v['held'])&set(v['training'])
    assert len(v['metrics']['leave_fluid_out'])==4
    print('SYNTHETIC campaign',json.dumps(dict(fluid_count=4,releases=20,
          leave_fluid_out=v['metrics']['leave_fluid_out'],checks=v['metrics']['checks']),sort_keys=True))
    with pytest.raises(ValueError):models.register_run(dict(setup=sid,experiment=blind,role='training'))
    service.approve(dict(setup=sid,revision=v['id'],approve=True))
    sample,_=run_fixture(sid,'coded unknown',.2,'diagnostic','unknown')
    d=dict(setup=sid,method='empirical',experiments=[sample])
    assert service.evaluate(d)['status']=='diagnostic estimate'
    run_fixture(sid,'dry fixture',0,'diagnostic','air')
    r=service.evaluate(d)
    assert r['status']=='validated physical measurement' and r['interval_cP'][0]<r['candidate_cP']<r['interval_cP'][1],r
    assert r['interval_cSt']!=r['interval_cP']
    print('SYNTHETIC unknown',json.dumps({k:r[k] for k in ('candidate_cP','interval_cP','interval_cSt','repeat_log_sd')}))
    assert models.groups_for(sid,'empirical')[0]['target']==5
    duplicate,_=run_fixture(sid,'standard 0',-.5,'holdout',day='2026-12-04')
    with pytest.raises(ValueError,match='Hold out entire'):service.build(sid,'empirical')
    storage.set_trial_acceptance(storage.list_trials(sample)[0]['id'],False,'Fixture rejection')
    assert service.evaluate(d)['status']=='WITHHOLD / RETEST'


def test_virtual_and_joint_stroke(rig):
    b=virtual.bank()
    assert isinstance(b['magnetic'],np.memmap)
    j=42
    rho=float(b['rho'][2])
    amps=b['amp'][2:4]
    groups=[]
    for idx in (j-4,j,j+5):
        rows=[dict(wave=virtual.curves(b,rho,a)[2,idx].tolist(),stroke=float(a),density=rho,temperature=25.,density_u=1.) for a in amps]
        groups.append(dict(fluid=str(idx),mu=b['mu'][idx],rows=rows))
    m,metrics=virtual.discrete_profile(groups)
    assert metrics['fit_ok'] and 2 in m['profiles']
    m['domain']=dict(density=[rho,rho],temperature=[24,26],stroke=[amps.min(),amps.max()],mu=[b['mu'][0],b['mu'][-1]])
    result=models.predict(m,'bank',groups[1]['rows'])
    assert result['candidate_cP']==pytest.approx(b['mu'][j])
    scores=virtual.design(rig,rho,b['mu'][j],m)
    assert scores['recommended']['information_gain_nats']>0 and scores['recommended']['stroke_mm']<40
    with pytest.raises(ValueError):virtual.design(dict(rig,clearance_mm=2),rho,b['mu'][j])


def test_continuous_shared_fit(rig):
    p=calibrate.decode(calibrate.START,rig)
    groups=[]
    for cp in (2,24,280):
        rows=[]
        for mm in (10.,18.):
            _,y,*_=forward.simulate([forward.profile_params(cp/1000,1010,p,mm/1000)],seconds=8,fs=40,substeps=4,nmem=24)
            rows.append(dict(wave=(y[0,::2]/(mm/1000)).tolist(),density=1010.,stroke=mm,alpha=0.))
        groups.append(dict(fluid=str(cp),mu=cp,rows=rows))
    profile,metrics=models.continuous(groups,rig)
    assert len(metrics['singular_values'])==11 and np.shape(metrics['parameter_correlation'])==(11,11)
    assert min(metrics['multistart_costs'])<1e-5 and profile['mass_kg']==pytest.approx(rig['mass_kg'],rel=.001)
    print('SYNTHETIC continuous',json.dumps(dict(costs=metrics['multistart_costs'],sigma_min=metrics['singular_values'][-1],
          sigma_max=metrics['singular_values'][0],identifiability_gate=metrics['fit_ok'])))


def test_historical_vectors_remain_separate(rig):
    v6=next(m for m in library.CATALOG if 'WORKING_ANCHORS_7' in m['filename'])
    old=next(m for m in library.CATALOG if 'historical_v4_2' in m['filename'])
    result=library.compare_datasets(v6['id'],old['id'])
    assert not result['can_merge_automatically'] and result['overlap']>0
    points=library.measured_vectors(v6['id'])
    assert sorted(p['z'] for p in points)[::6]==[90.,165.]
    assert not repo.records(rig['id'],'point')
    print('ARCHIVED measured sessions',json.dumps(result,sort_keys=True))
    # Current overlap observations are simulated; the archive is read verbatim.
    sid=rig['id']
    for role,zs in [('training',[90,130,165]),('validation',[100,145])]:
        d=imported(sid,zs,role)
        rows=json.loads(base64.b64decode(d['content']))
        for row in rows:
            point=next(p for p in points if p['z']==row['z_mm'])
            row.update({a+'_raw':point[a] for a in ('bx','by','bz')})
        d['content']=base64.b64encode(repo.encode(rows).encode()).decode()
        repo.import_data(d,True)
    d=dict(setup=sid,dataset=v6['id'])
    assert service.historical(d)['transferable']
    with pytest.raises(ValueError):service.historical(d,True)
    service.historical(dict(d,confirm=True),True)
    historic=[r for r in repo.records(sid,'point') if r['origin']=='verified historical transformation']
    assert {r['z'] for r in historic}=={110,120} and all(r['raw_sha256']==v6['id'] for r in historic)


def test_unusable_holdout_and_demo_snapshot(rig,monkeypatch):
    sid=rig['id']
    denied=dict(setup=sid,z=100,uncertainty=.1,session='practice',role='training')
    monkeypatch.setattr(service.DEVICE,'snapshot',lambda n:dict(source='demo',firmware='5.1'))
    with pytest.raises(ValueError,match='physical device'):service.capture_point(denied)
    assert not repo.records(sid,'point')
    eid,r=run_fixture(sid,'unqualified',0,'holdout',kind='blind',count=1)
    assert len(service.incomplete_holdouts(sid,'empirical',models.groups_for(sid,'empirical')))==1
    r=models.register_run(dict(setup=sid,experiment=eid,role='holdout',fluid='unqualified',batch='unqualified batch',
                          source='fixture truth',truth_cp=2,reference_T=25,u_cp=.003))
    assert r['archived']==1 and len(repo.records(sid,'trial'))==1
