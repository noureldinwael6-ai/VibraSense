"""Offline fixtures, including the measured-setup schema. Never real measurements."""
import csv
import io
import json
from pathlib import Path

import numpy as np
import pytest

from app import storage, twin, twin_api, twin_bank, twin_search as search
from test_m8_geometry import measured
from test_m8_twin_waveform import save, run, profile


def response(**kw):
    return run(**dict(dict(seconds=10,memory_limited=False),**kw))


def record(signal,**kw):
    return save(times=np.arange(len(signal))*10000,signal=signal,**kw)


def signed():
    c=twin.config(dict(rho=998.,cp=10.,seconds=10.,compare='none'))
    key=twin_bank.projection_key(c)
    t,mu,xyz,info=twin_bank.projected(key)
    target=xyz[2,26]
    samples=np.column_stack([np.interp(np.arange(801)/100,t,x) for x in target.T])
    return key,mu,xyz,json.loads(info),samples


def test_verified_bank_bound_and_full_refinement(monkeypatch):
    key,mu,xyz,info,samples=signed()
    tid=record(samples,invalid=(8,55,56,399))
    path=Path(storage.get_trial(tid)['folder'])/'raw.csv'
    before=path.read_bytes()
    data=response(recording=tid)
    w=data['waveform']
    result=data['search']
    assert not result['qualified'] and result['capture_sha256']==w['capture_sha256']
    bank=result['bank']
    assert bank['support']['coverage']<1 and bank['support']['pairs']==797
    assert 4<=bank['refined']<bank['candidates']==18*81
    assert bank['motion_sha256']==twin_bank.WAVE_SHA
    assert bank['matches'][0]['profile']==info['profile_ids'][2]
    assert bank['matches'][0]['simulation_cP']==mu[26]
    # Independent all-candidate calculation on the same masked recorded times.
    rows=np.asarray(w['rows'],float)
    ends=rows[:-1,6]
    weights=np.r_[0,ends]+np.r_[ends,0]
    use=weights>0
    t=rows[use,2]
    obs=rows[use,7:10]
    brute=[]
    for i,path_xyz in enumerate(xyz.reshape(-1,161,3)):
        res=np.column_stack([np.interp(t,np.arange(161)/20,x) for x in path_xyz.T])-obs
        err=np.sqrt(np.average((res**2).sum(axis=1),weights=weights[use]))
        brute.append((err,info['profile_ids'][i//81],mu[i%81]))
    for hit,(error,pid,visc) in zip(bank['matches'],sorted(brute)[:4],strict=True):
        assert hit['profile']==pid and hit['simulation_cP']==visc
        assert hit['rms_vector']==pytest.approx(error,abs=1e-12)
        assert hit['lower_bound']<=error+1e-12
    monkeypatch.setattr(twin_api,'result',lambda _:data)
    payload=twin_api.export('demo','json').body
    assert len(payload)<50000
    assert json.loads(payload)['search']==search.summary(result)
    export=list(csv.DictReader(io.StringIO(twin_api.export('demo','matches').body.decode())))
    assert len(export)==8 and all(x['simulation_only']=='True' for x in export)
    assert all(x['capture_sha256']==w['capture_sha256'] for x in export)
    assert path.read_bytes()==before
    print('Exact four nearest responses, refined',bank['refined'],'of',bank['candidates'])


def test_features_preserve_xyz_and_use_bounded_cache(monkeypatch):
    key,mu,xyz,info,samples=signed()
    search._features.cache_clear()
    ident=record(samples)
    initial=response(recording=ident)
    cache=search._features.cache_info
    assert cache().misses==1
    samples[700:780,0]+=.35
    other=response(recording=record(samples))
    assert cache().hits>=1
    assert other['search']['bank']['matches'][0]['rms_xyz'][0]>.08
    # The simulation features are reusable, scores and pairing are evidence specific.
    assert initial['search']['capture_sha256']!=other['search']['capture_sha256']
    assert initial['search']['bank']['matches'][0]['rms_vector']<1e-4
    response(recording=record(samples,invalid=(711,)))
    assert cache().misses==2
    other=response(recording=ident,sensor_mm=7)
    assert other['search']['bank']['status']=='compared' and cache().misses==3
    monkeypatch.setattr(search,'VERSION','different feature definition')
    response(recording=ident,sensor_mm=7)
    assert cache().misses==4 and cache().currsize==cache().maxsize==2
    assert twin_bank.projected.cache_info().maxsize==1
    assert search._local_path.cache_info().maxsize==20
    assert not xyz.flags.writeable
    monkeypatch.setattr(twin_bank,'source_key',lambda:('replacement',))
    with pytest.raises(ValueError,match='changed'):
        search.bank_search(initial['waveform'],key)


def test_selected_rig_whole_record_and_limits():
    xyz=np.asarray(response()['series'])[:,14:17]
    tid=record(xyz)
    a=response(recording=tid)
    local=a['search']['local']
    assert local['qualified'] is False and local['matches'][0]['simulation_cP']==10
    assert local['matches'][0]['rms_vector']==pytest.approx(a['waveform']['rms_vector'],abs=1e-12)
    assert local['support']['duration_s']==10
    assert a['search']['bank']['partial']
    old=search._local_path.cache_info()
    b=response(recording=tid)
    assert b['search']==a['search'] and search._local_path.cache_info().hits>old.hits
    xyz[900:,0]+=.3
    later=response(recording=record(xyz))
    assert later['search']['bank']==a['search']['bank']
    assert later['search']['local']['matches'][0]['rms_vector']>.09
    assert response(recording=tid,memory_limited=True)['search']['status']=='withheld'
    assert response(recording=tid,seconds=9)['search']['status']=='withheld'
    assert response(recording=tid,rho=1000)['search']['status']=='withheld'


def test_measured_setup_mock_and_unsupported_archive():
    rig=measured()
    settings=dict(configuration_matches=True,range_gauss=8,odr_hz=100)
    data=response(setup=rig['id'])
    xyz=np.array(data['series'])[:,14:17]
    ident=record(xyz,source='physical',setup=rig['id'],settings=settings)
    r=response(recording=ident,setup=rig['id'])
    assert r['waveform']['status']=='compared'
    assert r['search']['bank']['status']=='withheld'
    assert r['search']['local']['status']=='compared'
    assert not r['search']['qualified']
    values=twin_api.recording_settings(dict(recording=ident))
    assert values==dict(setup=rig['id'],temperature=25,stroke_mm=12,seconds=10,rho=998)
    assert response(recording=ident,setup='')['search']['status']=='withheld'
    f=Path(storage.get_trial(ident)['folder'])/'raw.csv'
    f.write_bytes(f.read_bytes()+b'\n')
    with pytest.raises(ValueError,match='does not match'):
        response(recording=ident,setup=rig['id'])
    with pytest.raises(twin_api.HTTPException):
        twin_api.recording_settings(dict(recording=ident))


def test_partial_support_and_no_bank_fallback(monkeypatch):
    xyz=np.asarray(response()['series'])[:,14:17]
    ident=record(xyz,invalid=range(101,278))
    r=response(recording=ident)
    assert r['waveform']['status']=='compared'
    assert r['search']['local']['status']=='compared'
    assert 'paired time' in r['search']['bank']['reason']
    monkeypatch.setenv('VIBRASENSE_RESEARCH_DIR',str(storage.HOME/'absent'))
    s=response(recording=ident)['search']
    assert s['local']==r['search']['local']
    assert s['bank']['status']=='withheld' and 'Missing' in s['bank']['reason']


def test_withheld_search_cannot_export(monkeypatch):
    result=response(recording=save(passed=False))
    assert result['search']['status']=='withheld'
    monkeypatch.setattr(twin_api,'result',lambda _:result)
    with pytest.raises(twin_api.HTTPException) as exc:
        twin_api.export('test','matches')
    assert exc.value.status_code==404
