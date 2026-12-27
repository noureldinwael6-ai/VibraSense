"""Review and download the exact built-in historical waveforms, never a live measurement."""
import csv
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app import preprocessing_review as review, server, storage
from app.m2 import capture, registry


@pytest.fixture(scope='module')
def frozen():
    base=Path(__file__).resolve().parents[2]
    manifest=json.loads((base/'evidence/m7/manifest.json').read_bytes())
    assert manifest['milestone']=='M7'
    return {row['path']:row['sha256'] for row in manifest['files']}


@pytest.fixture
def client(monkeypatch):
    def unexpected(*args,**kwargs):
        pytest.fail('The archive must not read or write a user trial')
    monkeypatch.setattr(storage,'get_trial',unexpected)
    monkeypatch.setattr(storage,'save_trial',unexpected)
    return TestClient(server.app)


@pytest.mark.parametrize('name',[*capture.WATER,capture.EXAMPLE])
def test_source_plot_review_and_zip_agree(client,frozen,name):
    synthetic=name==capture.EXAMPLE
    origin='synthetic' if synthetic else 'recorded export'
    rel='studio/engines/mathlab/capture.csv' if synthetic else 'studio/reference_data/'+name+'.csv'
    raw=(Path(__file__).resolve().parents[2]/rel).read_bytes()
    original=list(csv.DictReader(io.StringIO(raw.decode())))
    replay=client.get('/api/replay/'+name)
    assert replay.status_code==200,replay.text[:200]
    plot=replay.json()
    identity=plot['archive']
    assert identity['name']==name and identity['origin']==origin and identity['verified_against']=='M7'
    assert identity['raw_sha256']==frozen[rel]==hashlib.sha256(raw).hexdigest()
    assert identity['time_column']==('time_s' if synthetic else 't_ms')
    assert identity['time_unit']==('s' if synthetic else 'ms') and identity['xyz_unit']=='counts'
    assert identity['freshness']==('simulated' if synthetic else 'unknown')
    assert not plot['qualified'] and plot['derived']==[] and plot['source']=='replay'
    assert len(original)==len(plot['raw'])==(801 if synthetic else 1501)
    assert plot['raw'][-1][0]==(8 if synthetic else 14.999)

    path='/api/trials/'+name+'/preprocessing'
    quick=client.get(path).json()
    assert quick['archive']==identity and quick['origin']==origin
    assert quick['release_row']==(0 if synthetic else None)
    assert quick['release_source']==('synthetic alignment' if synthetic else 'unresolved')
    assert quick['retained']==len(original) and not quick['reconstructed']
    assert quick['representation']['units']==('signed hold fraction' if synthetic else 'noise scale')
    if synthetic:
        assert 'Synthetic' in quick['restriction'] and 'FRESHNESS_UNKNOWN' not in quick['flag_counts']
        assert identity['metadata_sha256']==frozen['studio/engines/mathlab/metadata.json']
    else:
        assert 'Static references unavailable' in quick['restriction']
        assert quick['flag_counts']['FRESHNESS_UNKNOWN']==1501
        assert quick['flag_counts'].get('STRONG_FIELD',0)==(4 if name=='water_batch1_fault' else 0)
        assert 'DIGITAL_RAIL' not in quick['flag_counts']
    choices=dict(refine=quick['review_id'])
    advanced=client.get(path,params=choices).json()
    assert advanced['archive']==identity and advanced['quick_id']==quick['review_id']
    assert advanced['review_id']!=quick['review_id'] and advanced['recovery']==quick['recovery']
    assert advanced['selection']['selected']==quick['selection']['selected']=='Observed turns'
    fit=advanced['selection']['candidates'][-1]
    assert fit['status']=='rejected' and 'residuals' in fit['reason']
    assert not advanced['qualified'] and not advanced['selection']['qualified']
    results=advanced['recovery']['results']
    for key,value,unit in [('period',.73,'s'),('frequency',1/.73,'Hz')]:
        d=results[key]
        assert d['status']=='diagnostic' and d['unit']==unit and d['value']==pytest.approx(value)
    assert results['magnetic_decay']['unit']=='1/s' and results['magnetic_decay']['status']=='diagnostic'
    for key,unit in [('displacement','mm'),('velocity','m/s'),('mechanical_damping','1/s'),
                     ('dynamic_viscosity','cP'),('kinematic_viscosity','cSt')]:
        d=results[key]
        assert d['status']=='withheld' and d['value'] is None and d['reason'] and d['unit']==unit

    response=client.get(path,params=dict(choices,download=advanced['review_id']))
    assert response.status_code==200 and response.headers['content-type']=='application/zip'
    with ZipFile(io.BytesIO(response.content)) as z:
        assert z.testzip() is None and z.read('raw.csv')==raw
        assert ('metadata.json' in z.namelist())==synthetic
        if synthetic:
            assert hashlib.sha256(z.read('metadata.json')).hexdigest()==identity['metadata_sha256']
        manifest=json.loads(z.read('manifest.json'))
        processed=z.read('processed.csv')
    assert manifest['source']['archive']==identity
    assert manifest['source']['capture_sha256']==identity['capture_sha256']
    assert manifest['review_id']==advanced['review_id'] and manifest['quick_id']==quick['review_id']
    assert manifest['processed_sha256']==hashlib.sha256(processed).hexdigest()
    assert manifest['recovery']['results']==results and 'Microseconds' in manifest['columns']['tick_us']
    rows=list(csv.DictReader(io.StringIO(processed.decode())))
    axes=['bx_raw','by_raw','bz_raw'] if synthetic else ['bx','by','bz']
    assert axes==identity['xyz_columns'] and 'displacement_mm' not in rows[0]
    for i,(src,drawn,row) in enumerate(zip(original,plot['raw'],rows,strict=True)):
        us=round(float(src['time_s'])*1e6) if synthetic else int(src['t_ms'])*1000
        xyz=[int(src[k]) for k in axes]
        assert drawn==[us/1e6,*xyz]
        assert int(row['row'])==i and int(row['tick_us'])==us
        assert [float(row['clean_'+axis]) for axis in 'xyz']==xyz
        assert row['retained']=='1' and row['reconstructed']=='0'
        if not synthetic:assert 'FRESHNESS_UNKNOWN' in row['flags']
    print(name,len(rows),'rows verified, seconds',plot['raw'][-1][0],
          'diagnostic Hz',round(results['frequency']['value'],6),'physical estimates withheld')


@pytest.mark.parametrize('name',[*capture.WATER,capture.EXAMPLE])
def test_original_m2_replay_decisions(name):
    result=registry.compare(capture.load(name),'quick')
    assert result['status']=='WITHHOLD_PHYSICAL_RESULT' and result['physical_cP'] is None
    assert all(row['weight']==0 and row['withhold'] for row in result['rows'])
    if name==capture.EXAMPLE:
        golden=json.loads((Path(__file__).resolve().parents[2]/'evidence/m2/golden.json').read_bytes())
        assert result['sha256']==golden['synthetic_audit']['input_sha256']
        assert 'SYNTHETIC_AUDIT_ONLY' in result['reasons']
    else:
        assert 'MISSING_ANCHORS' in result['reasons']
        assert result['processing']['e5_s'] is None
        if name=='water_batch1_fault':
            assert {'FIELD_RANGE','FINAL4_FIELD_FAULT'}<=set(result['reasons'])
            assert 'OVERFLOW_OR_CLIP' not in result['reasons']


@pytest.mark.parametrize('target',['water','synthetic','metadata'])
def test_changed_built_in_blocked_before_replay_review_and_download(client,tmp_path,monkeypatch,target):
    if target=='water':
        name=capture.WATER[0]
        path=tmp_path/'reference_data'/(name+'.csv')
        path.parent.mkdir()
        path.write_bytes(capture.archive_path(name).read_bytes())
        monkeypatch.setattr(storage,'ROOT',tmp_path)
    else:
        name=capture.EXAMPLE
        for item in ('capture.csv','metadata.json'):
            (tmp_path/item).write_bytes((capture.ROOT/item).read_bytes())
        path=tmp_path/('metadata.json' if target=='metadata' else 'capture.csv')
        monkeypatch.setattr(capture,'ROOT',tmp_path)
    result=review.buffered(name)
    key=result[0]['review_id']
    path.write_bytes(path.read_bytes()+b' ')
    with pytest.raises(ValueError,match='changed|checksum'):
        review.bundle(result,key)
    url='/api/trials/'+name+'/preprocessing'
    for endpoint in ('/api/replay/'+name,url,url+'?download='+key):
        resp=client.get(endpoint)
        assert resp.status_code==400 and 'checksum' in resp.json()['detail']
    path.unlink()
    assert client.get('/api/replay/'+name).status_code==400


def test_another_recording_cannot_reuse_a_review_id(client):
    key=client.get('/api/trials/water_batch1_last/preprocessing').json()['review_id']
    path='/api/trials/water_batch2_last/preprocessing'
    for field in ('refine','download'):
        response=client.get(path,params={field:key})
        assert response.status_code==400 and 'changed' in response.json()['detail']
