"""Regression tests for software safety gates. All 'physical' fixtures here are FAKE test data.
These are not experimental calibration or evidence of instrument accuracy.
"""
import json
import math
import uuid
import zipfile
from pathlib import Path
import numpy as np
import pytest
from app import storage, library, science
from app.device import DeviceManager


@pytest.fixture
def fresh(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    storage.init()
    return tmp_path


def experiment(kind='unknown',temperature=25.,release_mm=35.):
    d={'kind':kind,'name':'Synthetic test fixture','fluid':'Fixture water','density':1000,
       'temperature':temperature,'method':'direct','target_trials':3,'release_mm':release_mm}
    if kind=='known':d.update(reference_cp=5.0,reference_source='FIXTURE ONLY')
    return storage.create_experiment(d)


def save_fake_trial(eid,source='physical',quality=True,temperature=25.,release_mm=35.,E5=.2):
    meta={'capture_id':uuid.uuid4().hex,'reason':'COMPLETE','stretch_mm':release_mm,
          'temp_start':temperature,'temp_end':temperature}
    features={'period_s':.73,'frequency_hz':1/.73,'E5_signal_s':E5,
              'magnetic_decay_index_per_s':.33,'sample_rate_hz':100.,
              'measured_release_mm':release_mm,'fatal':[]}
    analysis={'temperature_c':temperature,'method':'direct','source':source}
    return storage.save_trial(eid,source,meta,[(0,0,1,2,3,5,1)],features,analysis,quality,
                              'Qualified' if quality else 'Bad release',meta['capture_id'])


def test_demo_cannot_be_approved_as_physical(fresh):
    e=experiment()
    t=save_fake_trial(e['id'],source='demo',quality=False)
    with pytest.raises(ValueError,match='Synthetic or demonstration'):
        storage.set_trial_acceptance(t['id'],True,'Operator tried to promote synthetic data')


def test_rejected_physical_cannot_be_overridden(fresh):
    e=experiment()
    t=save_fake_trial(e['id'],source='physical',quality=False)
    with pytest.raises(ValueError,match='original sensor/physics quality'):
        storage.set_trial_acceptance(t['id'],True,'Override rejected capture')


def test_operator_can_reject_and_reaccept_prequalified_physical(fresh):
    e=experiment()
    t=save_fake_trial(e['id'],source='physical',quality=True)
    storage.set_trial_acceptance(t['id'],False,'Repeat for consistency')
    assert storage.get_trial(t['id'])['accepted']==0
    storage.set_trial_acceptance(t['id'],True,'Accepted after visual review')
    assert storage.get_trial(t['id'])['accepted']==1


def test_ruler_check_at_training_anchor_is_not_independent(fresh):
    p=library.profile('historic-v6')
    a=next(q for q in p['anchors'] if q['z']==100.)
    obs=library.new_observation(p['id'],100,[a['bx'],a['by'],a['bz']],[1,1,1],'verification')
    assert obs['verification']['independent'] is False
    assert obs['verification']['passed_2mm'] is False
    with pytest.raises(ValueError,match='WITHHELD'):
        library.activate(p['id'],ack_geometry=True)


def test_separate_withheld_points_can_activate_a_new_candidate(fresh):
    anchors=[{'z':float(z),'bx':float(10000-z*30),'by':float(2000+z*5),'bz':float(-500-z*17)}
             for z in [90,100,110,120,130]]
    with storage.connect() as db:
        db.execute('INSERT INTO position_profiles(id,name,created,geometry,parent_id,source,anchors,active,verified,notes) '
                   'VALUES(?,?,?,?,?,?,?,?,?,?)',('fixture-profile','Fixture',storage.now(),'fixture-geometry',None,
                    'SYNTHETIC FOR TEST',json.dumps(anchors),0,0,'Never physical'))
    for z in [95,125]:
        xyz=[10000-z*30,2000+z*5,-500-z*17]
        o=library.new_observation('fixture-profile',z,xyz,[1,1,1],role='verification')
        assert o['verification']['independent']
        assert o['verification']['passed_2mm']
    result=library.activate('fixture-profile',True)
    assert result['verified']==1
    assert library.profile('historic-v6')['anchors_count']==7


def test_strong_field_and_nonfinite_distance_refused(fresh):
    for values in ([20000,0,0],[float('nan'),1,2],[1,2],[float('inf'),1,2]):
        assert library.solve('historic-v6',values)['z_mm'] is None


def test_temperature_never_assumed_25_for_science(fresh):
    f={'period_s':.73,'E5_signal_s':.2,'magnetic_decay_index_per_s':.33}
    assert science.feature_vector(f,1000,None) is None
    assert science.feature_vector(f,1000,25) is not None
    assert science.feature_vector(f,1000,float('nan')) is None


def setup_fixture_model(e,release_mm=35,temps=(25.,)):
    f={'period_s':.73,'E5_signal_s':.2,'magnetic_decay_index_per_s':.33}
    feature=science.feature_vector(f,1000,25).tolist()
    uid=uuid.uuid4().hex
    params={'coef':[math.log(1.)]+[0.]*5,'center':feature,'scale':[1.]*5,
            'mu_interval':[.5,2.0],'temperatures':list(temps),
            'training_features':[feature]*4,'method':'direct','release_mm_reference':release_mm,
            'apparatus_signature':science._apparatus_signature('prototype-1')}
    metric={'median_holdout_relative_error':.1,'training_ids':[]}
    with storage.connect() as db:
        db.execute('UPDATE fluid_models SET active=0')
        db.execute('INSERT INTO fluid_models(id,created,apparatus,name,method,state,training,metrics,parameters,active) '
                   'VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (uid,storage.now(),'prototype-1','FAKE fixture '+uid,'regularized',
                    'VALIDATED_EMPIRICAL_IN_SCOPE','[]',json.dumps(metric),json.dumps(params),1))
    for _ in range(3):save_fake_trial(e['id'],quality=True,temperature=25,release_mm=storage.get_experiment(e['id'])['metadata']['release_mm'])
    return uid


def test_app_configuration_change_invalidates_empirical_model(fresh):
    e=experiment()
    setup_fixture_model(e)
    assert science.infer_empirical(e['id'])['status']=='CALIBRATED_ESTIMATE'
    storage.set_apparatus({'id':'prototype-1','k':8,'name':'Changed stiffness','geometry':'changed'})
    assert science.infer_empirical(e['id'])['status']=='APPARATUS_CHANGED'


def test_release_and_temperature_must_match_reference(fresh):
    e=experiment(release_mm=25)
    setup_fixture_model(e,release_mm=35)
    assert science.infer_empirical(e['id'])['status']=='RELEASE_MISMATCH'
    e2=experiment(release_mm=35,temperature=42)
    setup_fixture_model(e2,release_mm=35,temps=(10,12))
    # Model selectors use the latest active one after this fixture insertion.
    assert science.infer_empirical(e2['id'])['status']=='TEMPERATURE_OUT_OF_SCOPE'


def test_out_of_distribution_magnetic_features_block_inference(fresh):
    e=experiment()
    setup_fixture_model(e)
    with storage.connect() as db:
        items=storage.rows(db,'SELECT id,features FROM trials WHERE experiment_id=?',(e['id'],))
        for item in items:
            f=json.loads(item['features']);f['E5_signal_s']=8.0
            db.execute('UPDATE trials SET features=? WHERE id=?',(json.dumps(f),item['id']))
    assert science.infer_empirical(e['id'])['status']=='OUTSIDE_REFERENCE_FEATURES'


def test_complete_backup_contains_database_and_raw_records(fresh):
    e=experiment()
    t=save_fake_trial(e['id'])
    p=storage.backup_all()
    with zipfile.ZipFile(p) as z:
        assert z.testzip() is None
        names=z.namelist()
        assert 'database/vibrasense.sqlite3' in names
        assert f'experiments/{e["id"]}/{t["id"]}/raw.csv' in names
        manifest=json.loads(z.read('backup_manifest.json'))
        assert any(d['path'].endswith('raw.csv') for d in manifest['entries'])


def test_demo_selftest_is_never_physical_acceptance(fresh):
    device=DeviceManager()
    device.connect('DEMO')
    status=device.diagnostics()
    assert status['mode']=='simulated'
    assert status['ready_for_raw_capture'] is False
    assert status['ready_for_viscosity_review'] is False
    assert status['hardware_accuracy_verified'] is False
    device.disconnect()


def test_port_cannot_be_taken_during_active_capture(fresh):
    device=DeviceManager()
    class Busy:
        def is_alive(self):return True
    device.capture_thread=Busy()
    with pytest.raises(ValueError,match='capture or raw-data download'):
        device.connect('DEMO')


def test_simulation_rejects_unphysical_buoyancy_and_spring_instability():
    from app import physics
    with pytest.raises(ValueError,match='Buoyancy exceeds'):
        physics.simulate({'mass_kg':.021,'radius_mm':40,'density':1000})
    with pytest.raises(ValueError,match='Unstable spring stiffness'):
        physics.simulate({'mass_kg':.085,'radius_mm':15,'density':1000,
                          'amplitude_mm':80,'cubic_eta':-.3})
    with pytest.raises(ValueError,match='Initial velocity'):
        physics.simulate({'initial_velocity':float('nan')})


def test_four_distinct_reference_fluids_train_without_sql_errors_or_leakage(fresh):
    """These are synthetic software fixtures labeled 'physical' solely to exercise SQL.
    They are stored in a disposable test-only database, not the application library.
    """
    standards=[('Mock water',1.,35),('Mock mixture A',10.,35),
               ('Mock mixture B',100.,35),('Mock oil',1000.,35)]
    for j,(label,visc,stretch) in enumerate(standards):
        e=storage.create_experiment({'kind':'known','name':label,'fluid':label,
            'density':1000+20*j,'temperature':25,'method':'direct',
            'reference_cp':visc,'reference_source':'SYNTHETIC UNIT TEST ONLY',
            'release_mm':stretch,'target_trials':5})
        for i in range(5):
            tr=save_fake_trial(e['id'],source='physical',quality=True,temperature=25,
                               release_mm=stretch,E5=.2+.015*j+.001*i)
            f=storage.get_trial(tr['id'])['features']
            f['period_s']=.72+.007*j+.0001*i
            f['magnetic_decay_index_per_s']=.1+.13*j+.001*i
            with storage.connect() as db:
                db.execute('UPDATE trials SET features=? WHERE id=?',(json.dumps(f),tr['id']))
    result=science.train_model('prototype-1')
    assert result['metrics']['groups']==4
    assert result['metrics']['measured_releases']==20
    assert len(result['metrics']['unique_fluids'])==4
    assert result['metrics']['reference_stretches_comparable'] is True
    assert result['state'] in ('VALIDATED_EMPIRICAL_IN_SCOPE','RESEARCH_ONLY_NOT_VALIDATED')
    assert len(science.models())==1


def test_mismatched_reference_release_amplitudes_prevent_model_validation(fresh):
    for j,(label,visc,stretch) in enumerate([('Water',1.,35),('Mix A',10.,35),
                                            ('Mix B',100.,35),('Oil',1000.,15)]):
        e=storage.create_experiment({'kind':'known','name':label,'fluid':label,
            'density':1000,'temperature':25,'method':'direct',
            'reference_cp':visc,'reference_source':'SYNTHETIC UNIT TEST ONLY',
            'release_mm':stretch,'target_trials':3})
        for i in range(3):save_fake_trial(e['id'],source='physical',quality=True,
                                         temperature=25,release_mm=stretch,E5=.2+.02*j+.001*i)
    result=science.train_model('prototype-1')
    assert result['state']=='RESEARCH_ONLY_NOT_VALIDATED'
    assert result['metrics']['reference_stretches_comparable'] is False
