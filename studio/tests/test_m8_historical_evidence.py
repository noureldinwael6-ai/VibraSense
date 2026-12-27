"""Read-only classification with real packaged bytes and disposable software trials."""
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app import acquisition, historical_evidence as history, library, preprocessing_review as review, server, storage
from app.m2 import capture
from app.m3 import repository
from app.m5 import retrieval
from test_m8_fluid_consistency import save_standard
from test_m8_ruler import SENSOR, capture as samples, points, revision, sid


def sha(data):
    return hashlib.sha256(data).hexdigest()


def dataset_id(filename):
    return next(r['id'] for r in library.CATALOG if r['filename']==filename)


@pytest.fixture
def client():
    return TestClient(server.app)


def check_record(item):
    assert item['automatic_calibration'] is False and item['qualified'] is False
    assert item['evidence_sha256']==repository.identifier({k:v for k,v in item.items() if k!='evidence_sha256'})
    assert item['unknown_fields']==[k for k,v in item['conditions'].items() if v is None]


@pytest.mark.parametrize('name',(*capture.WATER,capture.EXAMPLE))
def test_archive_provenance_across_replay_review_and_zip(client,name):
    raw = capture.archive_path(name).read_bytes()
    item = client.get('/api/history/evidence/recording/'+name).json()
    check_record(item)
    assert item['sha256']==sha(raw)==capture.ARCHIVE_SHA256[name]
    assert item['source_id']==name and item['archive']['verified_against']=='M7'
    if name==capture.EXAMPLE:
        assert item['classification']=='synthetic' and item['conditions']['temperature_C']==25.
        assert item['archive']['metadata_sha256']==sha(capture.example_metadata())
    else:
        assert item['classification']=='physically measured'
        assert item['conditions']['batch']==('water batch 2' if name=='water_batch2_last' else 'water batch 1')
        assert item['conditions']['temperature_C'] is None and item['conditions']['stretch_mm'] is None
        assert item['context_report']['matched'] and item['context_report']['classification']=='reported but unverified'
        assert item['variant']==('fault' if name.endswith('fault') else 'last')
    assert client.get('/api/replay/'+name).json()['evidence']==item
    result = review.buffered(name)
    assert review.preview(result)['evidence']==item
    with ZipFile(io.BytesIO(review.bundle(result,result[0]['review_id']))) as z:
        manifest = json.loads(z.read('manifest.json'))
        assert manifest['source']['evidence']==item and z.read('raw.csv')==raw


def test_water_position_is_reported_and_batches_never_merge(client,monkeypatch,tmp_path):
    path = '/api/history/evidence/recording/water_batch1_last'
    same = client.get(path,params=dict(current='water_batch1_fault')).json()
    assert same['compatibility']['status']=='unknown'
    different = client.get(path,params=dict(current='water_batch2_last')).json()
    d = different['compatibility']
    assert d['status']=='incompatible' and 'stretch_mm' in d['unknown_fields']
    assert d['changes']=={'batch':dict(historical='water batch 1',current='water batch 2')}
    assert d['current_evidence_sha256']==history.recording('water_batch2_last')['evidence_sha256']
    assert not d['automatic_calibration']
    monkeypatch.setattr(library,'ROOT',tmp_path)
    (tmp_path/'docs').mkdir()
    (tmp_path/'docs'/history.WATER_REPORT).write_text('wrong report',encoding='utf-8')
    item = client.get(path).json()
    assert not item['context_report']['matched'] and 'farther' not in item['basis']
    assert item['evidence_sha256']!=same['evidence_sha256'] and item['sha256']==same['sha256']


@pytest.mark.parametrize('file,counts',[
    ('MASTER_measured_plus_interpolated_paths.csv',{'physically measured':111,'interpolated':496}),
    ('interpolated_Z45_to200_1mm_CLEARLY_LABELED.csv',{'physically measured':32,'interpolated':124}),
    ('Original_629_position_plan_with_recovery_status.csv',{'physically measured':111,'planned or unsupported':518}),
    ('INDEPENDENT_RULER_VALIDATION_POSITIONS.csv',{'planned or unsupported':10}),
    ('SYNTHETIC_example_not_real.csv',{'synthetic':900}),
    ('GY273_recovered_calibration_2026-12-03.csv',{'reported but unverified':41}),
    ('COM3_v3_2026-12-08_measured.csv',{'physically measured':3}),
    ('VibraSense_v6_WORKING_ANCHORS_7.csv',{'physically measured':7}),
    ('VibraSense_historical_v7_111_UNCHANGED.csv',{'physically measured':111}),
    ('VibraSense_historical_v4_2_40_UNCHANGED.csv',{'physically measured':40}),
    ('Z_coarse_interpolated_1mm.csv',{'interpolated':151})])
def test_classify_selected_library_member(client,file,counts,monkeypatch):
    key = dataset_id(file)
    original = library.archive_bytes
    calls = []
    def selected(ident):
        calls.append(ident)
        return original(ident)
    monkeypatch.setattr(library,'archive_bytes',selected)
    item = client.get('/api/history/evidence/dataset/'+key).json()
    assert calls==[key]
    check_record(item)
    assert item['source_id']==item['sha256']==sha(original(key))
    assert item['origins']==library.META[key]['origins'] and item['counts']==counts
    assert sorted(i for g in item['groups'] for i in g['rows'])==list(range(library.META[key]['rows']))
    assert item['classification']==('mixed' if len(counts)>1 else next(iter(counts)))
    preview = client.get('/api/calibration/datasets/'+key).json()
    assert preview['evidence']==item
    print(file,counts)


def test_grouped_sessions_and_mixed_rows_remain_distinct():
    grouped = history.dataset(dataset_id('VibraSense_ALL_SESSIONS_158_POINTS.csv'))
    assert {g['session']:len(g['rows']) for g in grouped['groups']}=={
        'v4_2_previous_setup':40,'v7_previous_setup':111,'v6_working_2026-12-07':7}
    item = history.dataset(dataset_id('MASTER_measured_plus_interpolated_paths.csv'))
    assert {g['profile'] for g in item['groups']}=={'x_at_z60','z_coarse','z_dense','isolated_x80_z80'}
    assert any(0 in g['rows'] and g['classification']=='physically measured' for g in item['groups'])


@pytest.mark.parametrize('changed',['catalog','member','corrupt','water','index'])
def test_deny_changed_source_bytes(changed,tmp_path,monkeypatch,client):
    name = 'water_batch2_last'
    key = library.CATALOG[0]['id']
    route = '/api/history/evidence/dataset/'+key
    if changed=='water':
        data = capture.archive_path(name).read_bytes()
        monkeypatch.setattr(storage,'ROOT',tmp_path)
        (tmp_path/'reference_data').mkdir()
        capture.archive_path(name).write_bytes(data+b' ')
        route = '/api/history/evidence/recording/'+name
    elif changed=='index':
        path = tmp_path/'references.sqlite'
        path.write_bytes(retrieval.INDEX.read_bytes()+b' ')
        monkeypatch.setattr(retrieval,'INDEX',path)
        route = '/api/history/references?query=viscosity'
    else:
        folder = tmp_path/'calibrations'
        folder.mkdir()
        raw = library.archive_bytes(key)
        catalog = (library.ROOT/'calibrations'/'library.json').read_bytes()
        (folder/'library.json').write_bytes(catalog+(b' ' if changed=='catalog' else b''))
        with ZipFile(folder/'library.zip','w') as z:
            z.writestr(key+'.csv',raw+(b' ' if changed=='member' else b''))
        if changed=='corrupt': (folder/'library.zip').write_bytes(b'bad')
        monkeypatch.setattr(library,'ROOT',tmp_path)
        assert client.get('/api/calibration/datasets/'+key).status_code==400
    assert client.get(route).status_code==400


def test_bounded_report_access_and_opaque_ids(client):
    before = sha(retrieval.INDEX.read_bytes())
    query = 'damping viscosity'
    items = client.get('/api/history/references',params={'query':query}).json()
    assert 0<len(items)<=2
    for item,hit in zip(items,retrieval.retrieve_reference(query),strict=True):
        check_record(item)
        assert item['classification']=='reported but unverified'
        assert item['index_sha256']==before and item['sha256']==hit['sha256']
        assert item['section']==hit['section'] and item['source_id']==hit['id']
        assert item['excerpt']==hit['excerpt'] and len(item['excerpt'])<=300
    assert client.get('/api/history/references',params={'query':'x'*257}).status_code==400
    assert client.get('/api/history/evidence/dataset/unknown').status_code==400
    assert client.get('/api/history/evidence/path/anything').status_code==400
    assert client.post('/api/history/evidence/dataset/'+library.CATALOG[0]['id']).status_code==405
    assert before==sha(retrieval.INDEX.read_bytes())
    print('Frozen reference index unchanged',before)


def test_independence_is_scoped_and_revocable(sid,revision,client):
    name = save_standard(sid,revision)
    before = storage.get_trial(name)
    with storage.connect() as db:
        state = list(db.iterdump())
    item = client.get('/api/history/evidence/ruler/'+revision['id']).json()
    check_record(item)
    assert item['classification']=='independently verified'
    assert item['conditions']['geometry']==sid and item['applicable_mm']==[-25,25]
    assert [h['id'] for h in item['holdouts']]==[h['id'] for h in revision['metrics']['checks']]
    assert all(h['id'] in item['inputs'] for h in item['holdouts'])
    trial = history.lookup('recording',name,current=name)
    assert trial['classification']=='physically measured' and trial['input_hashes_match']
    assert trial['conditions']['batch']=='Simulated' and trial['registered']['trial']
    assert trial['compatibility']['status']=='recorded conditions match' and not trial['automatic_calibration']
    assert review.buffered(name)[0]['source']['evidence']['evidence_sha256']==trial['evidence_sha256']
    with storage.connect() as db:
        assert list(db.iterdump())==state
    assert storage.get_trial(name)==before
    print('Disposable signed ruler checks',item['applicable_mm'],'mm, holdouts',len(item['holdouts']))
    points(sid,'validation',[-10])
    assert client.get('/api/history/evidence/ruler/'+revision['id']).status_code==400
    assert history.recording(name)['classification']=='physically measured'


def buffered_trial(setup,number,*,sensor=SENSOR,stretch=14,temperature=25,origin='physical',repair=False):
    e = storage.get_experiment(storage.create_experiment(
        dict(kind='unknown',density=998,name='Software only',apparatus=setup,method='direct',release_mm=14))['id'])
    acquisition.bind_condition(e,origin,'5.1',sensor)
    m,rows = samples()
    m.update(capture_id=number,stretch_mm=stretch,temp_start=temperature,temp_end=temperature,magnetometer=sensor)
    if repair:
        rows[170] = (*rows[170][:5],0,0)
    return storage.save_trial(e['id'],origin,m,rows,{},dict(temperature_c=temperature),False,'Software only',number)['id']


@pytest.mark.parametrize('field,options',[
    ('geometry',{}),('temperature_C',dict(temperature=26)),('stretch_mm',dict(stretch=15)),
    ('range_gauss',dict(sensor=dict(SENSOR,range_gauss=2))),
    ('odr_hz',dict(sensor=dict(SENSOR,odr_hz=100))),
    ('sensor_config.configuration_matches',dict(sensor=dict(SENSOR,configuration_matches=False)))])
def test_current_conditions_separate_from_origin(client,sid,field,options):
    from test_m8_geometry import measured
    other = measured(odr='200',sensor_mm=6)['id'] if field=='geometry' else sid
    old = buffered_trial(sid,61)
    new = buffered_trial(other,62,**options)
    item = client.get('/api/history/evidence/recording/'+old,params=dict(current=new)).json()
    d = item['compatibility']
    assert d['status']=='incompatible' and list(d['changes'])==[field] and 'batch' in d['unknown_fields']
    value = item['conditions']
    for key in field.split('.'):
        value = value[key]
    assert d['changes'][field]['historical']==value
    assert item['classification']=='physically measured' and not item['accepted'] and not item['automatic_calibration']
    assert not storage.get_trial(old)['accepted'] and not storage.get_trial(new)['accepted']


def test_partial_sensor_context_is_unknown_and_timestamps_are_excluded(sid):
    old = buffered_trial(sid,65,sensor=dict(SENSOR,configuration_tick_us=123))
    new = buffered_trial(sid,66,sensor=dict(SENSOR,configuration_tick_us=789,osr=512))
    d = history.lookup('recording',old,current=new)['compatibility']
    assert d['status']=='unknown' and not d['changes'] and 'sensor_config.osr' in d['unknown_fields']
    assert 'configuration_tick_us' not in str(d)


def test_missing_conditions_and_legacy_integrity(sid,monkeypatch):
    old = buffered_trial(sid,62,temperature=None,stretch=None,sensor={})
    item = history.lookup('recording',old,current=old)
    assert item['compatibility']['status']=='unknown'
    assert {'temperature_C','stretch_mm','range_gauss','odr_hz'}<=set(item['unknown_fields'])
    trial = storage.get_trial(old)
    del trial['analysis']['input_sha256']
    monkeypatch.setattr(storage,'get_trial',lambda name:trial)
    legacy = history.recording(old)
    assert legacy['classification']=='reported but unverified' and not legacy['input_hashes_match']


def test_reconstruction_is_only_on_processed_columns(sid):
    name = buffered_trial(sid,63,origin='demo',repair=True)
    original = history.recording(name)
    result = review.buffered(name)
    item = review.preview(result)['evidence']
    check_record(item)
    assert original['classification']==item['classification']=='synthetic'
    assert 'derived' not in original and item['derived']['classification']=='reconstructed'
    assert item['derived']['rows']==[170] and item['derived']['columns']==['clean_x','clean_y','clean_z']
    with ZipFile(io.BytesIO(review.bundle(result,result[0]['review_id']))) as z:
        assert sha(z.read('raw.csv'))==original['sha256']
        assert json.loads(z.read('manifest.json'))['source']['evidence']==item


@pytest.mark.parametrize('filename',['metadata.json','raw.csv'])
def test_changed_buffered_inputs_rejected(sid,client,filename):
    name = buffered_trial(sid,64)
    path = Path(storage.get_trial(name)['folder'])/filename
    raw = path.read_bytes()
    # Change a single saved sample without altering the row count or CSV structure.
    changed = raw.replace(b'0,0,280,',b'0,0,281,',1) if filename=='raw.csv' else raw+b'\n'
    assert changed!=raw
    path.write_bytes(changed)
    assert client.get('/api/history/evidence/recording/'+name).status_code==400
    with pytest.raises(ValueError,match='checksum'):
        review.buffered(name)
