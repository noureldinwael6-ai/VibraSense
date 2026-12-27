"""Synthetic release and independently declared reference law. No device access."""
from copy import deepcopy
import io
import json
from zipfile import ZipFile

import numpy as np
import pytest

from app import acquisition, fluid_consistency as flow, preprocessing_review as review, rheology, storage
from app.m3 import models, repository
from test_m8_ruler import SENSOR, capture, points, revision, sample, sid

CONSTANT = dict(law='newtonian',evidence='Software certificate',rate_min_s=0.,rate_max_s=20.)
MODEL = dict(CONSTANT,law='rate_dependent',reference_rate_s=2.,index=.5,tau_s=.2)


def save_rate_fixture(setup,model):
    exp = sample(setup,ruler_revision=model['id'],kind='known',density_uncertainty=2,
                 reference_cp=10.,reference_source='Software reference')
    acquisition.bind_condition(exp,'physical','5.1',SENSOR)
    meta,rows = capture()
    meta['capture_id'] = 81
    # Different signed release from the ordinary standard. The shape alone says nothing about rheology.
    t = np.arange(len(rows)-80)*.01
    for i,z in enumerate(14*np.exp(-.62*t)*np.cos(8.7*t),80):
        rows[i] = (i,10000*i,round(20*z),round(-2*z),round(3*z),5,1)
    f,a,ok,reason = acquisition.analyze(exp,meta,rows,'physical')
    assert ok,reason
    return storage.save_trial(exp['id'],'physical',meta,rows,f,a,ok,reason,81)['id']


def registration(sid,name,law):
    exp = storage.get_experiment(storage.get_trial(name)['experiment_id'])
    return dict(experiment=exp['id'],setup=sid,role='diagnostic',batch='Software batch',fluid=exp['fluid'],
                source=exp['reference_source'],reference_T=25.,u_cp=.1,rheology=law)


def registered(sid,revision,law):
    name = save_rate_fixture(sid,revision)
    spec = registration(sid,name,law)
    assert models.register_run(spec)['eligible']==1
    return name,review.buffered(name)


@pytest.mark.parametrize('law,status',[(None,'unknown'),(CONSTANT,'newtonian'),
                                        (MODEL,'apparent'),(dict(MODEL,index=1.5),'apparent')])
def test_same_motion_different_evidence(sid,revision,law,status):
    name,trial = registered(sid,revision,law)
    r = trial[0]
    d = r['fluid_consistency']
    f,m,v = d['fluid'],d['motion'],d['interpretation']
    assert v['status']==status and not v['qualified']
    assert f['dynamic_cP']==10 and r['recovery']['results']['dynamic_viscosity']['value'] is None
    campaign = repository.records(sid,'campaign')[0]
    assert campaign['id']==f['campaign'] and campaign.get('rheology')==law
    if status=='unknown':
        assert 'rheology' not in campaign and 'dynamic_cP' not in v
        assert d['status']=='conditional' and d['reynolds']>0
        return
    assert f['rheology']==law and v['temperature_C']==25.
    assert (v['start'],v['stop'])==(83,1200)
    rate = m['speed_m_s']/.01
    assert v['rate_proxy_per_s']==pytest.approx(rate)
    low,high = m['speed_range_m_s']
    assert v['rate_range_per_s']==pytest.approx([low/.01005,high/.00995])
    if status=='newtonian':
        assert v['dynamic_cP']==10. and v['dynamic_range_cP']==[9.9,10.1]
        assert d['status']=='conditional' and r['sphere_drag']['status']=='conditional'
    else:
        assert d['status']=='withheld' and d['reynolds'] is None
        assert r['sphere_drag']['status']=='withheld' and not r['sphere_drag']['benchmark']
        assert 'coefficient' not in r['history_force']['runs'][0]['sphere']
        assert campaign['role']=='diagnostic'
        assert not models.groups_for(sid,'empirical')
        # Normalize the forward kernel viscosity at the documented reference rate.
        power = (law['index']-1)/2
        scale = (1+(.2*2)**2)**power
        expected = 10*(1+(.2*rate)**2)**power/scale
        assert v['dynamic_cP']==pytest.approx(expected)
        assert (expected < 10)==(law['index']<1)
        corners = [mu*(1+(.2*g)**2)**power/scale for mu in (9.9,10.1) for g in (low/.01005,high/.00995)]
        assert v['dynamic_range_cP']==pytest.approx([min(corners),max(corners)])
    lo,hi = v['dynamic_range_cP']
    assert v['dynamic_Pa_s']==pytest.approx(v['dynamic_cP']/1000)
    assert v['kinematic_m2_s']==pytest.approx(v['dynamic_Pa_s']/998)
    assert v['kinematic_cSt']==pytest.approx(v['kinematic_m2_s']*1e6)
    assert v['kinematic_range_cSt']==pytest.approx([lo,hi*1000/996])
    print('Synthetic',status,v.get('response','constant'),'rate proxy (/s), dynamic and sensitivity (cP)',
          rate,v['dynamic_cP'],lo,hi)


@pytest.mark.parametrize('law',[
    dict(MODEL,law='custom'),dict(MODEL,evidence=' '),dict(MODEL,evidence='x'*501),
    dict(MODEL,rate_min_s=-1),dict(MODEL,rate_max_s=0),dict(MODEL,rate_max_s=np.inf),
    dict(MODEL,reference_rate_s=21),dict(MODEL,reference_rate_s=None),dict(MODEL,index=1),
    dict(MODEL,index=0),dict(MODEL,index=True),dict(MODEL,tau_s=-1),dict(MODEL,tau_s=np.nan),
    dict(CONSTANT,tau_s=.1),dict(CONSTANT,law='rate_dependent'),{},'newtonian'])
def test_malformed_declarations(law):
    with pytest.raises(ValueError):
        rheology.declaration(law,'known','diagnostic')


@pytest.mark.parametrize('kind,role',[('unknown','diagnostic'),('blind','holdout'),('air','diagnostic'),
                                      ('known','training'),('known','validation'),('known','holdout')])
def test_no_unsupported_campaign(kind,role):
    with pytest.raises(ValueError):
        rheology.declaration(MODEL,kind,role)


def test_invalid_or_changed_registration(sid,revision):
    name = save_rate_fixture(sid,revision)
    data = registration(sid,name,MODEL)
    for change in (dict(role='training'),dict(reference_T=None),dict(u_cp=0.),dict(u_cp=10.),
                   dict(batch=' '),dict(rheology=dict(MODEL,tau_s=None))):
        with pytest.raises(ValueError):
            models.register_run(dict(data,**change))
    assert not repository.records(sid,'campaign') and not repository.records(sid,'trial')
    assert models.register_run(data)['eligible']==1
    original = repository.records(sid,'campaign')
    assert models.register_run(data)['eligible']==1
    for law in (None,CONSTANT,dict(MODEL,tau_s=.4)):
        with pytest.raises(ValueError,match='frozen'):
            models.register_run(dict(data,rheology=law))
    assert repository.records(sid,'campaign')==original


@pytest.mark.parametrize('law',[dict(CONSTANT,rate_min_s=8.5),dict(MODEL,rate_max_s=10.)])
def test_no_extrapolation_even_when_center_inside(sid,revision,law):
    _,trial = registered(sid,revision,law)
    d = trial[0]['fluid_consistency']
    v = d['interpretation']
    assert law['rate_min_s'] < v['rate_proxy_per_s'] < law['rate_max_s']
    assert v['status']=='withheld' and 'outside' in v['reason'] and 'dynamic_cP' not in v
    assert d['reynolds'] is None and trial[0]['sphere_drag']['status']=='withheld'


def test_scope_and_provenance(sid,revision):
    name,trial = registered(sid,revision,MODEL)
    r,s,_ = trial
    for key,value in [('trial','other'),('experiment','other'),('revision','other'),('setup','other'),
                      ('density_kg_m3',999.),('temperature_C',24.9)]:
        src = deepcopy(r['source'])
        src['density_input'][key] = value
        d = flow.compare(r,s,src,None,storage.get_trial(name))
        assert d['interpretation']['status']=='withheld' and d['reynolds'] is None
    f = r['fluid_consistency']['fluid']
    m = r['fluid_consistency']['motion']
    for change in (dict(start=0),dict(stop=1100),dict(diameter_mm=22.),dict(ruler_revision='other')):
        assert rheology.interpret(r,s,r['source'],f,dict(m,**change))['status']=='withheld'
    for change in (dict(reference_C=24.4),dict(basis='empirical sample estimate'),dict(record=''),
                   dict(rheology=dict(MODEL,index=1e200))):
        assert rheology.interpret(r,s,r['source'],dict(f,**change),m)['status']=='withheld'
    for key,value in [('reconstructed',True),('reliable',False),('observed',False),('segment',2)]:
        changed = deepcopy(s)
        changed[key][100] = value
        d = flow.compare(r,changed,r['source'],None,storage.get_trial(name))
        assert d['interpretation']['status']=='withheld' and d['reynolds'] is None


def test_zero_rate_anchor_and_empirical_limit():
    law = dict(MODEL,reference_rate_s=0.)
    assert rheology._factor(law,0.)==1.
    assert rheology._factor(law,5.)==pytest.approx(2**(-.25))
    result = rheology.unknown(dict(basis='empirical sample estimate',dynamic_cP=8.))
    assert result['status']=='unknown' and 'empirical' in result['reason'] and 'dynamic_cP' not in result


def test_review_hash_and_download(sid,revision,monkeypatch):
    name = save_rate_fixture(sid,revision)
    before = storage.get_trial(name)
    unregistered = review.buffered(name)
    assert unregistered[0]['fluid_consistency']['interpretation']['status']=='withheld'
    models.register_run(registration(sid,name,MODEL))
    trial = review.buffered(name)
    quick = review.preview(trial)
    with pytest.raises(ValueError,match='changed'):
        review.bundle(trial,unregistered[0]['review_id'])
    original = review._encoded(trial[0])
    refined = review.refine(trial,quick['review_id'])
    full = review.preview(refined)
    assert review._encoded(trial[0])==original and trial[0]['recovery']==refined[0]['recovery']
    assert full['fluid_consistency']==quick['fluid_consistency']
    with ZipFile(io.BytesIO(review.bundle(refined,full['review_id']))) as z:
        m = json.loads(z.read('manifest.json'))
        assert m['fluid_consistency']==full['fluid_consistency']
        assert m['fluid_consistency']['fluid']['rheology']==MODEL
        assert m['fluid_consistency']['interpretation']['status']=='apparent'
        assert m['recovery']['results']['dynamic_viscosity']['value'] is None
        assert z.read('raw.csv')==trial[2].read_bytes()
    assert before==storage.get_trial(name)
    with monkeypatch.context() as patch:
        patch.setattr(rheology,'VERSION','changed')
        assert review.buffered(name)[0]['review_id']!=quick['review_id']
    points(sid,'validation',[-10])
    changed = review.buffered(name)
    with pytest.raises(ValueError,match='changed'):
        review.bundle(changed,full['review_id'])
    with ZipFile(io.BytesIO(review.bundle(changed,changed[0]['review_id']))) as z:
        result = json.loads(z.read('manifest.json'))['fluid_consistency']['interpretation']
        assert result['status']=='withheld' and 'dynamic_cP' not in result
        assert z.read('raw.csv')==trial[2].read_bytes()
