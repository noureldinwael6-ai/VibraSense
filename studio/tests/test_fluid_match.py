"""Unknown-sample inference uses only the waveform and independent properties."""
import csv
import io
import json
import os
from pathlib import Path
import zipfile

import pytest

from app import storage
from app.bench import catalog, model, service
from app.bench.unified import engine, matching
from test_bench import lab, wave


def test_nearby_families_and_out_of_range():
    candidates=matching.shortlist(.957,1000,19.34,55)
    assert candidates['closest']=='Water' and not candidates['identity_verified']
    assert {'Sucrose','Glycerol'} <= {r['family'] for r in candidates['candidates']}
    assert matching.shortlist(1,1000,None,None)['status']=='missing'
    assert matching.shortlist(1e6,1000,20,None)['status']=='no_close_match'
    assert matching.shortlist(1,1000,-30,None)['closest'] is None
    assert matching.shortlist(10,1000,20,None,[dict(label='Standard A',properties=(10,1000,20))])['closest']=='Standard A'
    assert matching.at_temperature({5:(1,900),15:(4,1000)},10)==pytest.approx((2,950,10))
    bank=matching.project_models()
    assert len(bank)>=2 and all(b['setup']==model.digest(model.RIG) for b in bank.values())


def test_project_models_are_independent_of_trial_labels(lab):
    key=catalog.ingest(wave(),'test.csv','unknown',model.RIG_ID)[0]
    row=service.report(dict(key=key,density=1000))['trial']
    u=dict(dynamic_cP=1,density_kg_m3=1000,records=[dict(diagnostic_cP=1)])
    row['raw_sha256']=engine.ANCHORS['air']
    assert all('excluded' in m['reason'] for m in matching.comparisons(row,u,[])['methods'])
    row['raw_sha256']='unknown'
    row['flags']=['LOW_COHERENCE']
    assert all(not m.get('linear_cP') for m in matching.comparisons(row,u,[])['methods'])


def test_sensor_configuration_is_not_a_clock():
    a=dict(sensor=dict(profile='test',temperature_c=19,configuration_tick_us=2,range_gauss=8))
    b=dict(sensor=dict(a['sensor'],temperature_c=20,configuration_tick_us=5))
    assert engine.sensor_signature(a)==engine.sensor_signature(b)
    b['sensor']['range_gauss']=2
    assert engine.sensor_signature(a)!=engine.sensor_signature(b)


def recording():
    path=os.getenv('VS_UNKNOWN_ARCHIVE')
    if not path:
        pytest.skip('Set VS_UNKNOWN_ARCHIVE to the original e57ceb76 experiment ZIP.')
    return Path(path).read_bytes()


@pytest.mark.parametrize('blind',[True,False])
def test_archived_unknown(lab,blind):
    data=recording()
    if blind:
        target=io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(data)) as z,zipfile.ZipFile(target,'w') as out:
            for name in z.namelist():
                raw=z.read(name)
                if name=='experiment_summary.json':
                    summary=json.loads(raw)
                    summary['experiment'].update(fluid='Castor oil',label='Oil',reference_cp=800)
                    raw=json.dumps(summary).encode()
                if 'provisional' not in name:
                    out.writestr(name,raw)
        data=target.getvalue()
    imported=lab.post('/api/bench/import?name=blind.zip&role=unknown&apparatus=prototype-1',content=data).json()
    assert len(imported['keys'])==2 and imported['preferred']==imported['keys'][1]
    def report(key):
        response=lab.post('/api/bench/result',json=dict(key=key,question='Which fluids are similar?'))
        assert response.status_code==200,response.text[:200]
        return response.json()
    incomplete=report(imported['keys'][0])['unified']
    assert incomplete['status']=='incomplete' and not incomplete.get('dynamic_cP')
    assert not incomplete.get('fluid_match')
    out=report(imported['preferred'])
    u=out['unified']
    assert u['conditional_setup'] and u['status']=='research_only'
    assert u['usable']==1 and u['attempts']==2
    ledger=u['trial_review']
    assert ledger['comparisons']==ledger['recovered']==1
    partial,recovered=ledger['items']
    assert partial['label']=='Partial recording' and partial['samples']==612
    assert not partial['diagnostic_cP'] and 'without a cue' in partial['tip']
    assert recovered['selected'] and recovered['recovered'] and recovered['fresh']==2285
    assert recovered['diagnostic_cP']==u['dynamic_cP']
    assert u['dynamic_cP']==pytest.approx(.95666887,rel=1e-4)
    assert u['estimate_cP'] is None and not u['validated']
    assert u['records'][0]['original']=='Excluded' and 'LOW_COHERENCE' in u['records'][0]['flags']
    assert u['fluid_match']['closest']=='Water' and u['fluid_match']['ambiguous']
    assert u['fluid_match']['density_uncertainty']==55
    assert u['knowledge']['comparison']['project_profiles']>=2
    assert out['cards'][0]['title']=='Fluid candidates'
    url='/api/bench/export/'+out['id']
    assert lab.get(url).json()['unified']==u
    result=next(csv.DictReader(io.StringIO(lab.get(url+'?kind=csv').text)))
    assert result['closest_fluid']=='Water' and result['identity_verified']=='False'
    assert not result['verified_viscosity_cP']
    with storage.connect() as db:
        r=catalog.load(db,imported['preferred'])
    for patch in (dict(setup='different'),dict(flags=['CONFIG_MISMATCH']),dict(interval=[0,10])):
        assert engine.release(dict(r,**patch),1000).get('diagnostic_cP') is None
    entry=next(item for item in catalog.unpack(data,'test.zip') if item[0]==r['key'])
    meta,ex=entry[2],entry[3]['experiment']
    assert engine.prototype_capture(r,meta,ex)
    assert not engine.prototype_capture(r,dict(meta,operator_cancelled=True),ex)
    assert not engine.prototype_capture(r,meta,dict(ex,method='displacement'))
    assert not engine.prototype_capture(dict(r,firmware='other'),meta,ex)
    with storage.connect() as db:
        db.execute("UPDATE bench_files SET data=? WHERE hash=?",(b'damaged',r['file']))
    engine.features.cache_clear()
    assert engine.release(r,1000)['status']=='integrity'


def test_project_discovery(lab,tmp_path,monkeypatch):
    from app.bench import project
    monkeypatch.setattr(project,'root',lambda:tmp_path)
    raw=recording()
    for folder in ('Data and sheets','VibraSense_Codex/evidence'):
        (tmp_path/folder).mkdir(parents=True)
        (tmp_path/folder/'example_experiment.zip').write_bytes(raw)
    listing=service.action(dict(action='project_list'))
    assert len(listing['files'])==1 and listing['controls']==10
    key=listing['files'][0]['id']
    a=service.action(dict(action='project_review',id=key))
    assert a['preferred']==a['keys'][1]
    assert service.action(dict(action='project_review',id=key))==a
    assert len(service.library()['records'])==2
    assert lab.post('/api/bench/action',json=dict(action='project_review',id='../example_experiment.zip')).status_code==400
    assert service.report(dict(key=a['preferred']))['unified']['fluid_match']['closest']=='Water'
    assert (tmp_path/'Data and sheets/example_experiment.zip').read_bytes()==raw
