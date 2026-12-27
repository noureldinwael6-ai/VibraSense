"""M8.5C unit identities and synthetic data in disposable profiles only."""
import io
import json
from zipfile import ZipFile

import numpy as np
import pytest

from app import acquisition, fluid_consistency as flow, physics, preprocessing_review as review, science, storage
from app.m3 import models
from test_m8_ruler import SENSOR, capture, points, revision, sample, sid


def save_standard(setup, model, *, register=True):
    e=sample(setup, ruler_revision=model['id'], kind='known', density_uncertainty=2,
             reference_cp=10, reference_source='Software control')
    acquisition.bind_condition(e,'physical','5.1',SENSOR)
    meta,rows=capture()
    features,analysis,ok,reason=acquisition.analyze(e,meta,rows,'physical')
    assert ok,reason
    name=storage.save_trial(e['id'],'physical',meta,rows,features,analysis,ok,reason,1)['id']
    if register:
        assert register_standard(setup,e)['eligible']==1
    return name


def register_standard(setup,e,temperature=25):
    return models.register_run(dict(experiment=e['id'],setup=setup,role='diagnostic',batch='Simulated',
                                    source=e['reference_source'],fluid=e['fluid'],reference_T=temperature,u_cp=.1))


@pytest.mark.parametrize('unit,value',[('cP',9),('Pa·s',.009),('cSt',10),('m²/s',1e-5)])
def test_viscosity_units_and_round_trips(unit,value):
    expected=dict(dynamic_Pa_s=.009,dynamic_cP=9,kinematic_m2_s=1e-5,kinematic_cSt=10)
    assert flow.viscosities(value,unit,density_kg_m3=900)==pytest.approx(expected)
    for rho in (700.,998.,1530.):
        v=flow.viscosities(value,unit,density_kg_m3=rho)
        for key,other in zip(expected,('Pa·s','cP','m²/s','cSt')):
            assert flow.viscosities(v[key],other,density_kg_m3=rho)==pytest.approx(v)


def test_si_reynolds_and_existing_forward_equation():
    assert flow.reynolds(speed_m_s=.1,diameter_mm=20,density_kg_m3=900,dynamic_cP=9)==pytest.approx(200)
    assert flow.reynolds(speed_m_s=0,diameter_mm=20,density_kg_m3=900,dynamic_cP=9)==0
    sim=physics.simulate(dict(radius_mm=10,density=900,mu_cp=9,seconds=1,initial_velocity=-.1))
    for row in sim['series']:
        assert flow.reynolds(speed_m_s=abs(row[2]),diameter_mm=20,density_kg_m3=900,
                             dynamic_cP=9)==pytest.approx(row[5])


@pytest.mark.parametrize('bad',[None,True,'1',-1,0,float('nan'),float('inf')])
def test_reject_unresolved_or_nonphysical_inputs(bad):
    for key in ('diameter_mm','density_kg_m3','dynamic_cP','speed_m_s'):
        if key=='speed_m_s' and bad==0:continue
        args=dict(speed_m_s=1,diameter_mm=20,density_kg_m3=900,dynamic_cP=9)
        args[key]=bad
        with pytest.raises(ValueError):flow.reynolds(**args)


@pytest.mark.parametrize('unit,value',[('Pa',1),('mm/s',2),('cps',5),('cP',5e-324),('m²/s',1e308)])
def test_unsupported_units_and_range(unit,value):
    with pytest.raises(ValueError):flow.viscosities(value,unit,density_kg_m3=1000)


def test_review_and_manifest_follow_campaign_and_ruler(sid,revision):
    name=save_standard(sid,revision,register=False)
    before=storage.get_trial(name)
    first=review.buffered(name)
    assert first[0]['fluid_consistency']['reynolds'] is None
    assert 'Register' in first[0]['fluid_consistency']['reason']
    assert register_standard(sid,storage.get_experiment(before['experiment_id']))['eligible']==1
    result=review.buffered(name)
    r,s,path=result
    with pytest.raises(ValueError,match='changed'):review.bundle(result,first[0]['review_id'])
    d=r['fluid_consistency']
    assert d['status']=='conditional' and not d['qualified']
    assert r['recovery']['results']['dynamic_viscosity']['value'] is None
    f,m=d['fluid'],d['motion']
    assert f['setup']==sid and f['reference']=='Software control' and f['basis']=='independent reference'
    assert f['density_kg_m3']==998 and f['kinematic_cSt']==pytest.approx(10000/998)
    assert f['kinematic_range_cSt']==pytest.approx([9.9,10100/996])
    assert m['diameter_mm']==20 and m['ruler_revision']==revision['id']
    assert m['start']==83 and m['stop']==len(s['tick_us'])==1200
    assert m['saved_full_trace_m_s']==before['features']['peak_velocity_m_s']
    assert m['speed_m_s']==pytest.approx(.08728434,rel=1e-5)
    assert d['reynolds']==pytest.approx(998*.02*m['speed_m_s']/.01)
    low,high=m['speed_range_m_s']
    assert len(set(m['derivative_sensitivity_m_s']))==3
    for v,dv in zip(m['speeds_m_s'],m['derivative_sensitivity_m_s']):
        assert low<=v-dv<v+dv<=high
    assert d['reynolds_range']==pytest.approx([996*.0199*low/.0101,1000*.0201*high/.0099])
    assert review.preview(result)['fluid_consistency']==d
    refined=review.refine(result,r['review_id'])
    assert review.preview(refined)['fluid_consistency']==d
    with ZipFile(io.BytesIO(review.bundle(refined,refined[0]['review_id']))) as z:
        assert json.loads(z.read('manifest.json'))['fluid_consistency']==d
        assert z.read('raw.csv')==path.read_bytes()
    print('Synthetic standard, release U (m/s), Re, sensitivity',m['speed_m_s'],d['reynolds'],d['reynolds_range'])
    points(sid,'validation',[-10])
    stale=review.buffered(name)
    assert stale[0]['fluid_consistency']['reynolds'] is None
    assert stale[0]['fluid_consistency']['fluid']==f
    with pytest.raises(ValueError,match='changed'):review.bundle(stale,r['review_id'])
    assert storage.get_trial(name)==before


def test_out_of_temperature_scope(sid,revision):
    name=save_standard(sid,revision,register=False)
    e=storage.get_experiment(storage.get_trial(name)['experiment_id'])
    assert register_standard(sid,e,26)['eligible']==0
    d=review.buffered(name)[0]['fluid_consistency']
    assert d['reynolds'] is None and 'fluid' not in d and '0.5' in d['reason']


def test_incompatible_campaign_or_changed_density(sid,revision,monkeypatch):
    name=save_standard(sid,revision)
    trial=storage.get_trial(name)
    r,s,_=review.buffered(name)
    e=storage.get_experiment(trial['experiment_id'])
    for change in (dict(temperature=None),dict(source='demo'),dict(accepted=False),
                   dict(analysis=dict(trial['analysis'],temperature_before_c=85))):
        assert 'fluid' not in flow.compare(r,s,r['source'],None,dict(trial,**change))
    for edit in (dict(density=1020),dict(reference_cp=11),dict(reference_source='changed'),
                 dict(apparatus='different'),dict(kind='blind'),dict(metadata=dict(e['metadata'],density_unit='g/mL')),
                 dict(metadata=dict(e['metadata'],density_uncertainty=None))):
        monkeypatch.setattr(storage,'get_experiment',lambda _:dict(e,**edit))
        d=flow.compare(r,s,r['source'],None,trial)
        assert d['reynolds'] is None and 'fluid' not in d
    with storage.connect() as db:
        db.execute("UPDATE cal_records SET body='{}' WHERE kind='campaign'")
    monkeypatch.setattr(storage,'get_experiment',lambda _:e)
    d=flow.compare(r,s,r['source'],None,trial)
    assert d['reynolds'] is None and 'identity' in d['reason']


def test_empirical_unit_check_stays_separate_from_speed(sid,monkeypatch):
    e=sample(sid,method='direct',density_uncertainty=2)
    acquisition.bind_condition(e,'physical','5.1',SENSOR)
    meta,rows=capture()
    f,a,ok,reason=acquisition.analyze(e,meta,rows,'physical')
    assert ok,reason
    name=storage.save_trial(e['id'],'physical',meta,rows,f,a,ok,reason,1)['id']
    summary=dict(status='empirical estimate',density=998,trial_ids=[name],model_revision='software control',
                 viscosity_cP=9.98,kinematic_cSt=10,indicative_error_fraction=.1)
    monkeypatch.setattr(review,'_sample_context',lambda _:summary)
    d=review.buffered(name)[0]['fluid_consistency']
    assert d['fluid']['kinematic_cSt']==pytest.approx(10) and d['reynolds'] is None
    assert 'signed ruler' in d['reason']
    for change in (dict(kinematic_cSt=9.98),dict(indicative_error_fraction=None),dict(indicative_error_fraction=1),
                   dict(model_revision=None),dict(density=990),dict(trial_ids=['unrelated'])):
        monkeypatch.setattr(review,'_sample_context',lambda _:dict(summary,**change))
        assert 'fluid' not in review.buffered(name)[0]['fluid_consistency']


@pytest.mark.parametrize('fault',['valid','demo','rejected','incomplete','gap','spike','repair','clock','unreliable',
                                  'diameter','length_u','setup','zero','revision','release','ruler_u','travel',
                                  'stale_speed','missing_speed','magnetic_only','jitter'])
def test_known_speed_and_independent_gates(monkeypatch,fault):
    # Constant signed velocity. A constant offset must not change the derivative.
    t=np.arange(150)*.01
    z=8-10*t
    rig=dict(setup='a',sphere_diameter_mm=20,radius_m=.01,length_u_mm=.1,up_limit_mm=20,down_limit_mm=20)
    ruler=dict(setup='a',revision='signed',inverse_reliable=True,uncertainty_mm=.01,reference_errors_mm=dict(eq=.1))
    source=dict(origin='physical',accepted=True,input_hashes_match=True,sphere_setup=rig)
    s=dict(displacement_mm=z,tick_us=np.arange(len(z))*10000,segment=np.zeros(len(z)),spike_axes=['']*len(z),
           reliable=np.ones(len(z),bool),retained=np.ones(len(z),bool),reconstructed=np.zeros(len(z),bool))
    results=dict(recording=dict(status='complete'),velocity=dict(value=science.ruler_speed(t,z)),displacement=dict(value=14.9))
    r=dict(ruler=ruler,release_row=10,timing_breaks=0,references=dict(equilibrium=[0,0,0]),recovery=dict(results=results))
    monkeypatch.setattr(flow,'_fluid',lambda *args:dict(setup='a',density_kg_m3=900,density_u_kg_m3=1,
                                                       dynamic_cP=9,dynamic_u_cP=.1))
    if fault=='demo':source['origin']='demo'
    if fault=='rejected':source['accepted']=False
    if fault=='incomplete':results['recording']['status']='incomplete'
    if fault=='gap':s['segment'][42:]=1
    if fault=='spike':s['spike_axes'][42]='X'
    if fault=='repair':s['reconstructed'][44]=True
    if fault=='clock':s['tick_us'][45]=s['tick_us'][44]
    if fault=='unreliable':s['reliable'][55]=False
    if fault=='diameter':rig['sphere_diameter_mm']=10
    if fault=='length_u':rig['length_u_mm']=20
    if fault=='setup':rig['setup']='b'
    if fault=='zero':r['references']['equilibrium']=None
    if fault=='revision':ruler['inverse_reliable']=False
    if fault=='release':r['release_row']=None
    if fault=='ruler_u':ruler['uncertainty_mm']=1.
    if fault=='travel':rig['down_limit_mm']=7.
    if fault=='stale_speed':results['velocity']['value']*=2
    if fault=='missing_speed':results['velocity']['value']=None
    if fault=='magnetic_only':s['weighted']=s.pop('displacement_mm')
    if fault=='jitter':s['tick_us'][105]+=1500
    d=flow.compare(r,s,source,None,{})
    if fault=='valid':
        assert d['motion']['speed_m_s']==pytest.approx(.01)
        assert d['reynolds']==pytest.approx(20)
        assert d['reynolds_range'][0]<20<d['reynolds_range'][1]
    else:
        assert d['status']=='withheld' and d['reynolds'] is None and d['reason']
