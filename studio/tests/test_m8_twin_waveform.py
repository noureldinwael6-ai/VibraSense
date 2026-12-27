"""Disposable captures only, including the fixture that exercises physical-source checks."""
import csv
import io
import json
from pathlib import Path

import numpy as np
import pytest
from fastapi import HTTPException

from app import acquisition,storage,twin,twin_api,twin_waveform
from app.m2 import capture
from test_m8_geometry import measured

DEFAULTS=dict(fs=100,seconds=2,compare='none',memory_limited=True)
CUE=30


@pytest.fixture(autouse=True)
def profile(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    storage.init()


def run(**changes):
    return twin.run(twin.config({**DEFAULTS,**changes}),lambda *_:None)


def save(*,source='demo',setup='prototype-1',passed=True,settings=None,metadata=None,
         times=None,signal=None,invalid=(),firmware='5.1',broken=False,statuses=None):
    exp=storage.create_experiment(dict(name='Test only',density=998,kind='unknown',apparatus=setup))
    acquisition.bind_condition(storage.get_experiment(exp['id']),source,firmware)
    if times is None:
        times=np.arange(201)*10000
    if signal is None:
        signal=np.column_stack([np.zeros((len(times),2)),np.cos(times*1.4e-5)])
    eq=np.array([22,-31,110])
    held=eq+[0,0,10000]
    ticks=[[i,10000*i,*held.tolist(),1,1] for i in range(CUE)]
    for j,(us,v) in enumerate(zip(times,signal,strict=True)):
        xyz=eq+np.rint(10000*v).astype(int)
        status=(statuses or {}).get(j,1)
        ticks.append([j+CUE,int(us)+CUE*10000,*xyz.tolist(),status,int(j not in invalid)])
    if broken:
        ticks[-1][0]+=1
    m=dict(eq=eq.tolist(),held=held.tolist(),onset=CUE,count=len(ticks),capture_id=72,
           stretch_mm=12,reason='COMPLETE',magnetometer=settings)
    m.update(metadata or {})
    if m.get('onset') is None:
        del m['onset']
    analysis=dict(practice_passed=source=='demo' and passed,temperature_c=25 if source=='physical' else None)
    trial=storage.save_trial(exp['id'],source,m,ticks,{},analysis,passed,'Test only',72)
    return trial['id']


def test_saved_match_full_xyz_late_shape_change_and_reuse(monkeypatch):
    nominal=run(compare='fluid')
    assert 'waveform' not in nominal and nominal['recording'] is None
    xyz=np.array(nominal['series'])[:,14:17]
    tid=save(signal=xyz)
    before=capture.load(tid)
    monkeypatch.setattr(twin.forward,'simulate_with_memory',lambda *_:pytest.fail('Unnecessary new solve'))
    match=run(recording=tid,compare='fluid')
    w=match['waveform']
    assert w['version']==twin_waveform.VERSION and not w['qualified'] and w['source']=='demo'
    assert w['status']=='compared' and w['rms_vector']<5.1e-5
    assert w['samples']==w['paired']==w['contributing']==201
    assert w['coverage']==1 and w['covered_s']==2 and w['release_index']==CUE
    assert w['rows'][0][:3]==[CUE,300000,0.]
    assert w['input_sha256']['raw.csv']==before.raw_sha256 and w['capture_sha256']==before.digest
    assert capture.load(tid)==before and match['recording']==twin.replay(tid)
    for key in ('series','compare','magnetic','config','bank_support','stats','warnings'):
        if key=='config':
            assert match[key]==dict(nominal[key],recording=tid)
        else:
            assert match[key]==nominal[key]
    # Preserve Z, endpoints and early decay. A transverse error late in the trace must count.
    xyz[150:200,0]+=.2
    other=run(recording=save(signal=xyz),compare='fluid')['waveform']
    assert other['rms_xyz'][0]==pytest.approx(.1)
    assert other['rms_xyz'][1:]==w['rms_xyz'][1:]
    assert other['rms_vector']==pytest.approx(np.hypot(.1,w['rms_vector']))
    print('Synthetic matched vector RMS',w['rms_vector'],'late transverse change',other['rms_vector'])


def test_jittered_observation_times_gaps_invalid_brackets_and_exports(monkeypatch):
    times=np.arange(201)*10000
    times[1::2]+=750
    times=np.delete(times,[158,159])
    tid=save(times=times,invalid=[4,31])
    result=run(recording=tid,fs=50,gaps=.05)
    w=result['waveform']
    assert w['status']=='compared' and w['invalid_recorded']==2 and w['time_breaks']==1
    assert w['samples']==199 and 0<w['invalid_simulated']<20
    assert .8<w['coverage']<1
    monkeypatch.setattr(twin_api,'result',lambda _:result)
    report=json.loads(twin_api.export('test','json').body)
    assert len(twin_api.export('test','json').body)<50000
    assert report['waveform']=={k:v for k,v in w.items() if k!='rows'}
    assert report['replay_sha256']==w['input_sha256']['raw.csv']
    assert run(**report['config'])==result
    out=twin_api.export('test','waveform')
    assert out.headers['content-disposition'].endswith('waveform.csv"')
    rows=list(csv.DictReader(io.StringIO(out.body.decode())))
    assert len(rows)==199 and rows[157]['to_next_used']=='0'
    assert all(r['source']=='demo' and r['capture_sha256']==w['capture_sha256'] for r in rows)
    assert report['waveform']['recorded_context']['stroke_mm']==12
    base=np.array(result['series'])
    integral=duration=0.
    for i,(row,t) in enumerate(zip(rows,times/1e6,strict=True)):
        assert int(row['index'])==i+CUE and float(row['elapsed_s'])==t
        valid=np.interp(t,base[:,0],base[:,17])==1
        assert int(row['simulation_valid'])==valid
        assert int(row['observed_valid'])==(i not in (4,31))
        if not valid or i in (4,31):
            assert row['residual_z_normalized']=='' and row['paired']=='0'
        else:
            assert float(row['base_z_normalized'])==pytest.approx(np.interp(t,base[:,0],base[:,16]))
        if int(row['to_next_used']):
            dt=(times[i+1]-times[i])/1e6
            assert dt<=.015 and int(rows[i+1]['paired'])
            duration+=dt
            integral+=dt*sum(float(r['residual_z_normalized'])**2 for r in rows[i:i+2])/2
    assert duration==pytest.approx(w['covered_s'])
    assert w['rms_vector']==pytest.approx(np.sqrt(integral/duration))
    print('Irregular timestamps, missing rows and simulated gaps',w['paired'],w['samples'],w['coverage'])


@pytest.mark.parametrize('invalid,expected',[
    (dict(passed=False),'quality'),(dict(broken=True),'sequence'),(dict(metadata=dict(onset=None)),'release cue'),
    (dict(metadata=dict(onset=-1)),'release index'),(dict(metadata=dict(held=None)),'references'),
    (dict(metadata=dict(held=[22,-31,111])),'reference span'),(dict(metadata=dict(stretch_mm=11)),'distance'),
    (dict(metadata=dict(held=[18000,0,0])),'model range'),(dict(metadata=dict(reason='ABORTED')),'complete'),
    (dict(times=np.arange(211)*10000),'duration'),(dict(times=np.arange(49)*10000),'50 contributing'),
    (dict(invalid=range(40,100)),'80%'),(dict(invalid=range(201)),'80%'),
    (dict(times=np.arange(101)*20000),'80%'),(dict(times=np.zeros(51,dtype=int)),'increase')])
def test_withhold_and_preserve_trajectory(invalid,expected,monkeypatch):
    r=run(recording=save(**invalid))
    w=r['waveform']
    assert r['series'] and w['status']=='withheld' and expected in w['reason']
    assert 'rms_vector' not in w and 'rows' not in w
    monkeypatch.setattr(twin_api,'result',lambda _:r)
    with pytest.raises(HTTPException) as err:
        twin_api.export('test','waveform')
    assert err.value.status_code==404


def test_masked_knots_and_coverage_limit():
    obs=dict(time_s=np.array([0.,.01,.02,.03]),normalized_xyz=np.eye(4,3),
             sensor_valid=np.array([True,False,True,True]))
    _,valid=twin_waveform._sample(np.array([-.01,0.,.005,.01,.015,.02,.025,.03,.04]),obs)
    assert valid.tolist()==[False,True,False,False,False,True,True,True,False]
    w=run(recording=save(invalid=range(40,79)))['waveform']
    assert w['coverage']==.8 and w['status']=='compared'
    assert run(recording=save(invalid=range(40,80)))['waveform']['status']=='withheld'


def test_faster_simulation_gap_between_valid_recorded_ticks():
    # Sample 133 of 401 occurs at 665 ms, between the 660 and 670 ms reads.
    r=run(recording=save(),fs=200,gaps=1/401)
    assert [i for i,row in enumerate(r['series']) if not row[17]]==[133]
    w=r['waveform']
    assert w['paired']==201 and w['intervening_gaps']==1
    assert w['covered_s']==pytest.approx(1.99)
    used=twin_waveform.COLUMNS.index('to_next_used')
    assert [row[used] for row in w['rows'][65:68]]==[1,0,1]


def test_skipped_conversion_is_fresh_but_overflow_stale_and_strong_field_are_excluded():
    signal=np.zeros((201,3))
    signal[13,0]=(18000-22)/10000
    r=run(recording=save(signal=signal,statuses={10:5,11:3,12:0}))
    assert [row[-1] for row in r['recording']['rows'][CUE+10:CUE+14]]==[1,0,0,0]
    w=r['waveform']
    assert w['paired']==198 and w['coverage']==pytest.approx(.98)
    assert all(row[-3:]==[None]*3 for row in w['rows'][11:14])


@pytest.mark.parametrize('field',['raw.csv','metadata.json'])
def test_changed_receipt_refuses_score(field):
    tid=save()
    trial=storage.get_trial(tid)
    path=Path(trial['folder'])/field
    original=path.read_bytes()
    changed=original+b' ' if field=='metadata.json' else original.replace(b'10110,',b'10111,',1)
    assert changed!=original
    path.write_bytes(changed)
    w=run(recording=tid)['waveform']
    assert w['status']=='withheld' and 'checksums' in w['reason']
    assert path.read_bytes()==changed


def test_archived_replay_and_separate_timing_assumptions():
    for archive in capture.WATER:
        r=run(recording=archive)
        assert r['recording']==twin.replay(archive)
        assert 'freshness' in r['waveform']['reason']
    tid=save()
    for options in (dict(jitter_us=100),dict(release_late_ms=5),dict(conversion_hz=70),
                    dict(lateral_x_mm=1,lateral_y_mm=0,lateral_hz=1)):
        assert 'base pose' in run(recording=tid,magnetic=options)['waveform']['reason']


def test_matching_measured_setup_software_fixture_and_vetoes():
    rig=measured()
    sensor=dict(configuration_matches=True,range_gauss=8,odr_hz=100)
    tid=save(source='physical',setup=rig['id'],settings=sensor)
    data=dict(setup=rig['id'],recording=tid)
    result=run(**data)
    w=result['waveform']
    assert w['status']=='compared' and not w['qualified'] and w['source']=='physical',w
    for edits,reason in [(dict(setup=''),'same measured'),(dict(setup=measured(sensor_mm=5)['id']),'same measured'),
                         (dict(rho=1030),'density'),(dict(temperature=23),'temperature'),
                         (dict(stroke_mm=9),'distance')]:
        assert reason in run(**{**data,**edits})['waveform']['reason']
    print('Software fixture with measured setup schema only, matching and incompatible contexts verified')


@pytest.mark.parametrize('firmware,settings,reason',[
    ('other',None,'firmware'),('5.1',None,'readback'),
    ('5.1',dict(configuration_matches=True,range_gauss=2,odr_hz=100),'readback')])
def test_saved_instrument_identity_checks(firmware,settings,reason):
    rig=measured()
    tid=save(source='physical',setup=rig['id'],settings=settings,firmware=firmware)
    assert reason in run(recording=tid,setup=rig['id'])['waveform']['reason']
