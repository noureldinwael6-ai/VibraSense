"""M8.2A · synthetic magnetic observations only. Never open a serial device."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import threading

import numpy as np
import pytest

from app import raw_recording as raw, raw_references, reference_analysis as analysis
from test_m8_sensor import rig, KEY
from test_m8_streaming import wait_for, finish

PATH = '/api/raw/31/1/references'


def wire(i, x=25000):
    return ((0xffff0000+i*10000) & 0xffffffff, x, -23000, 99, 1, 1, 6)


def sample(xyz, i):
    return (wire(i)[0], tuple(xyz), ['STRONG_FIELD'])


def estimate(samples, settings=True):
    selected = raw.reference_interval('EQUILIBRIUM', {}, len(samples))
    return analysis.estimate(selected, samples,
                             None if settings is None else {'configuration_matches': settings})


@pytest.mark.parametrize('scale', [5, 300])
def test_noise_scales_with_signal_and_keeps_cross_axis_covariance(scale):
    rng = np.random.default_rng(81)
    noise = rng.normal(size=(100,3))
    noise[:,1] += .9 * noise[:,0]
    center = [25000,-23000,300]
    xyz = np.rint(center + scale*noise).astype(int)
    xyz[11] = [-31000,0,200]  # isolated spike
    r = estimate([sample(v,i) for i,v in enumerate(xyz)])
    assert r['status']=='estimated' and r['stationary'] and not r['qualified']
    assert r['used_start']==0 and r['used_stop']==100
    assert np.max(np.abs(np.subtract(r['xyz'],center))) < .5*scale
    assert np.all(np.array(r['uncertainty']) > 0)
    assert r['covariance'][0][1] > .3*scale**2
    assert r['noise'][0] > scale/2 and r['mad'][0] > 0
    assert r['gaps']==0 and r['duration_s']==pytest.approx(.99)


def test_quantized_steady_level_and_one_count_per_tick_drift():
    steady = estimate([sample([25000+i%3,200,-50],i) for i in range(100)])
    assert steady['stationary'] and steady['xyz']==[25001,200,-50]
    assert steady['noise'][0] > 1 and steady['drift_counts_s']==[0,0,0]
    drift = estimate([sample([25000+i,200,-50],i) for i in range(100)])
    assert not drift['stationary'] and drift['status']=='provisional'


def test_motion_and_stationary_window_selection():
    ramp = [sample([21000+i*100, 4, 5],i) for i in range(100)]
    moving = estimate(ramp)
    assert moving['status']=='provisional' and not moving['stationary']
    assert moving['drift_counts_s'][0]==pytest.approx(10000)
    plateau = [sample([26000,4,5],i) for i in range(50,100)]
    held = estimate(ramp[:50]+plateau)
    assert held['stationary'] and held['used_start']==50 and held['used_stop']==100
    assert held['xyz']==[26000,4,5]
    assert estimate(plateau, None)['status']=='provisional'
    assert estimate(plateau, False)['status']=='unavailable'


@pytest.mark.parametrize('delta', [0, -10, 21000])
def test_no_stitching_across_clock_or_invalid_samples(delta):
    samples=[sample([2,3,4],i) for i in range(30)]
    samples[15]=(samples[14][0]+delta, (2,3,4), [])
    r=estimate(samples)
    assert r['status']=='unavailable' and r['gaps']>=1 and 'xyz' not in r
    samples[15]=(wire(15)[0],None,['OVERFLOW'])
    assert estimate(samples)['status']=='unavailable'


def mark(c,label,**options):
    response=c.post('/api/raw/mark',json={**KEY,'label':label,'reference':options})
    assert response.status_code==200,response.text
    return response.json()['reference']


def review(c):
    response=c.get(PATH)
    assert response.status_code==200,response.text
    return response.json()


def test_signed_holds_reselection_and_immutable_archive(rig):
    host,p,c=rig
    p.batch=[wire(i) for i in range(100)]
    host.raw_start(31,1)
    wait_for(lambda:host.state()['raw']['saved']==100)
    eq=mark(c,'EQUILIBRIUM')
    assert (eq['start'],eq['stop'])==(0,100)
    # Stale, overflow, rail and three-byte reads all remain recorded.
    bad=[(1,2,3,0,0,0),(1,2,3,3,3,6),(32767,2,3,1,3,6),(-13,25,0,1,2,3)]
    p.rows.extend((wire(i)[0],*bad[i%4]) for i in range(100,200))
    wait_for(lambda:host.state()['raw']['saved']==200)
    mark(c,'HOLD',side='positive')
    after=review(c)
    failed=after['references'][-1]
    assert after['equilibrium_id']==eq['id'] and failed['status']=='unavailable'
    assert set(failed['flags']) >= {'STALE','OVERFLOW','DIGITAL_RAIL','AXIS_IO_ERROR'}
    assert failed['fresh_rows']==0 and host.raw_active
    p.rows.extend(wire(i,26000 if i<250 else 24000) for i in range(200,300))
    wait_for(lambda:host.state()['raw']['saved']==300)
    mark(c,'HOLD',side='positive',start=200,stop=250,distance_mm=10)
    mark(c,'HOLD',side='negative',start=250,stop=300,distance_mm=10)
    live=review(c)
    positive, negative = live['references'][-2:]
    assert positive['status']=='estimated'
    # The constant strong Y axis spans both holds while X changes by 2000.
    assert negative['status']=='provisional' and 'POSSIBLE_NONLINEARITY' in negative['flags']
    for hold in (positive,negative):
        assert hold['equilibrium_id']==eq['id']
        assert hold['secant_counts_per_mm']==[100,0,0] and hold['snr']>3
    assert live['references'][-1]['role']=='negative'
    assert live['preview_start']==250 and len(live['preview'])==50
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected' and p.starts==1
    archive=review(c)
    assert archive['references']==live['references'] and archive['source_sha256']
    folder=raw.directory(31,1)
    before={f:raw.file_hash(f) for f in folder.iterdir() if f.is_file()}
    request=dict(label='HOLD',reference=dict(side='negative',start=260,stop=290),
                 source_sha256=archive['source_sha256'])
    assert c.post(PATH,json={**request,'source_sha256':'different'}).status_code==400
    assert c.post(PATH,json=request).status_code==200
    corrected=review(c)
    assert corrected['references'][:-1]==archive['references']
    last=corrected['references'][-1]
    assert last['start']==260 and 'secant_counts_per_mm' not in last
    assert all(raw.file_hash(f)==digest for f,digest in before.items())
    assert not raw.verify(folder)['qualified']
    with sqlite3.connect(folder/'reference_choices.sqlite3') as db:
        with pytest.raises(sqlite3.IntegrityError,match='immutable'):
            db.execute('DELETE FROM choices')
    db.close()
    (folder/'events.jsonl').write_text('changed')
    assert c.get(PATH).status_code==400 and c.post(PATH,json=request).status_code==400


def test_empty_mark_then_overlap_and_low_contrast(rig):
    host,p,c=rig
    p.batch=[]
    host.raw_start(31,1)
    first=mark(c,'EQUILIBRIUM')
    assert first['stop']==0 and review(c)['references'][0]['status']=='unavailable'
    p.rows.extend(wire(i) for i in range(70))
    wait_for(lambda:host.state()['raw']['saved']==70)
    eq=mark(c,'EQUILIBRIUM',start=0,stop=30)
    mark(c,'HOLD',side='positive',start=20,stop=50)
    mark(c,'HOLD',side='negative',start=30,stop=70,distance_mm=10)
    report=review(c)
    overlap,weak=report['references'][-2:]
    assert 'overlap' in overlap['reasons'][0] and 'snr' not in overlap
    assert weak['snr']==0 and weak['status']=='provisional' and 'secant_counts_per_mm' not in weak
    assert report['equilibrium_id']==eq['id']
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected'


def test_reject_bad_selection_and_damaged_journal(rig):
    host,p,c=rig
    p.batch=[wire(i) for i in range(50)]
    host.raw_start(31,1)
    wait_for(lambda:host.state()['raw']['saved']==50)
    for options in [dict(start=-1,stop=22),dict(start=True,stop=32),dict(stop=51,start=10),
                    dict(start=3),dict(start=10,stop=10),dict(side='left'),
                    dict(side='negative',distance_mm=-9),dict(distance_mm=1)]:
        assert c.post('/api/raw/mark',json={**KEY,'label':'HOLD','reference':options}).status_code==400
    assert review(c)['references']==[]
    assert c.get(PATH+'?start=0&stop=51').status_code==400
    assert c.post(PATH,json={}).status_code==400
    mark(c,'EQUILIBRIUM')
    assert c.get(PATH+'?start=5&stop=26').json()['preview_start']==5
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected'
    folder=raw.directory(31,1)
    # Corrupt a private fixture copy to exercise the unsealed packet reader.
    with sqlite3.connect(folder/'journal.sqlite3') as db:
        db.execute('DROP TRIGGER frozen_packets')
        db.execute("UPDATE packets SET sha='invalid' WHERE start=0")
    db.close()
    with pytest.raises(ValueError,match='verification'):
        raw_references._journal(folder,31,1,None,None)
    assert review(c)['source_sha256']  # sealed evidence remains independently readable


def test_slow_review_does_not_block_receiver_marker_or_seal(rig,monkeypatch):
    host,p,c=rig
    p.batch=[wire(i) for i in range(40)]
    host.raw_start(31,1)
    wait_for(lambda:host.state()['raw']['saved']==40)
    saved=mark(c,'EQUILIBRIUM')
    entered,release=threading.Event(),threading.Event()
    original=analysis.estimate

    def delayed(*args):
        entered.set()
        assert release.wait(10)
        return original(*args)

    monkeypatch.setattr(analysis,'estimate',delayed)
    with ThreadPoolExecutor(max_workers=1) as worker:
        report=worker.submit(raw_references.review,31,1)
        try:
            assert entered.wait(3)
            p.rows.extend(wire(i) for i in range(40,160))
            wait_for(lambda:host.state()['raw']['saved']==160)
            assert mark(c,'HOLD',side='negative')['start']==60
            host.raw_stop(31,1)
            assert finish(host)['phase']=='connected'
            assert raw.verify(raw.directory(31,1))['rows']==160
        finally:
            release.set()
        assert report.result()['references'][0]['id']==saved['id']
    assert len(review(c)['references'])==2 and p.starts==1
