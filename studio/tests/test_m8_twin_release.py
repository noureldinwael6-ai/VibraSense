"""Release alignment is a window on synthetic time, independent of the acquisition clock."""
import csv
import io
import json

import numpy as np
import pytest

from app import twin, twin_api, twin_release, vector_field


def run(data):
    return twin.run(twin.config(data),lambda *_:None)


@pytest.mark.parametrize('key',vector_field.RELEASE_KEYS)
@pytest.mark.parametrize('bad',[True,None,'5',-.001,2000.001,.0001,np.inf,np.nan])
def test_invalid_release_bounds(key,bad):
    with pytest.raises(ValueError,match='release'):
        twin.config(dict(magnetic={key:bad}))


@pytest.mark.parametrize('origin',[0.,-2.,3.,1000.,1_700_000_000.])
def test_elapsed_bounds_at_supplied_origin(origin):
    t=origin+np.array([0.,.009999,.01,.010001,.02])
    obs=twin.observe_trajectory(t,np.zeros_like(t),dict(magnetic=dict(release_late_ms=10)))
    release=obs['release']
    assert obs['version']==twin_release.VERSION and release['epoch_s']==origin
    np.testing.assert_array_equal(obs['time_s'],t)
    cols=release['columns']
    assert cols['release_read_phase'].tolist()==cols['release_signal_phase'].tolist()==[0,0,1,1,1]
    low=cols['release_read_min_s']
    assert low[1]<low[2]==0<low[3]
    np.testing.assert_allclose(cols['release_signal_max_s'],t-origin)
    assert release['summary']['post_min']==3 and release['summary']['post_max']==5


def test_relative_time_required_when_microsecond_precision_is_lost():
    t=2**32+np.array([0.,.01,.02])
    with pytest.raises(ValueError,match='relative seconds'):
        twin.observe_trajectory(t,np.zeros_like(t),dict(magnetic=dict(release_late_ms=.001)))


def test_jitter_without_conversions_uses_read_clock_and_masks():
    t=np.arange(201)/100
    data=dict(fs=100,gaps=.08,magnetic=dict(jitter_us=4000,release_late_ms=50))
    obs=twin.observe_trajectory(t,np.zeros_like(t),data)
    clock=obs['jitter']['time_s']
    usable=obs['jitter']['sensor_valid']
    cols=obs['release']['columns']
    assert not usable.all() and not np.array_equal(clock,t)
    np.testing.assert_allclose(cols['release_read_min_s'],clock-.05,atol=1e-14)
    np.testing.assert_array_equal(cols['release_signal_max_s'].compressed(),clock[usable])
    np.testing.assert_array_equal(cols['release_post_valid'],usable & (clock>=.05))


def test_one_sided_limits_and_coverage():
    data=dict(seconds=2,fs=50,compare='none')
    a=run(dict(data,magnetic=dict(release_early_ms=2000)))
    release=a['magnetic']['release']
    assert a['config']['magnetic']['release_late_ms']==0
    assert release['earliest_s']==-2 and release['latest_s']==0
    assert release['pre_release'] is release['comparison'] is None
    assert not release['early_context_complete'] and release['base']['post_min']==101
    b=run(dict(data,magnetic=dict(release_late_ms=2000)))
    release=b['magnetic']['release']
    assert release['early_context_complete'] and release['base']['post_min']==1
    assert release['base']['first_certain_post_s']==2 and release['base']['first_possible_post_s']==0
    assert release['signal_clock']==release['attempt_clock']=='time_s'


def test_asymmetric_hold_bounds_are_shared_and_include_release():
    mag=dict(hand_peak_mm=1,hand_duration_s=.5,hand_lead_s=.25,release_early_ms=20,release_late_ms=30)
    r=run(dict(seconds=2,fs=100,compare='law',magnetic=mag))
    release=r['magnetic']['release']
    assert release['early_context_complete'] and release['simulated_release_s']==0
    hold=release['pre_release']
    assert (hold['before'],hold['ambiguous'],hold['post_min'],hold['post_max'])==(198,2,0,2)
    assert hold['first_possible_post_s']==pytest.approx(-.02) and hold['first_certain_post_s'] is None
    free=release['base']
    assert free==release['comparison']
    assert (free['before'],free['ambiguous'],free['post_min'],free['post_max'])==(0,3,198,201)
    assert free['first_certain_post_s']==pytest.approx(.03)
    for trace,expected in [(r['pre_release'],[-1]*198+[0,0]),(r,[0]*3+[1]*198)]:
        index=trace['columns'].index('release_signal_phase')
        assert [row[index] for row in trace['series']]==expected


def test_late_read_of_earlier_conversion_and_absent_signal():
    t=np.array([0,.009,.017,.022])
    mag=dict(conversion_hz=100,release_late_ms=15)
    def observe(loss=0,**kwargs):
        data=dict(magnetic=dict(mag,conversion_loss_pct=loss))
        return twin.observe_trajectory(t,np.zeros_like(t),data,**kwargs)['release']
    release=observe()
    columns=release['columns']
    assert columns['release_read_phase'].tolist()==[0,0,1,1]
    assert columns['release_signal_phase'].tolist()==[0,None,0,1]
    assert columns['release_post_valid'].tolist()==[False,False,False,True]
    assert release['summary']==dict(attempts=4,ambiguous_attempts=2,usable=3,before=0,ambiguous=2,
        post_min=1,post_max=3,first_possible_post_s=0.,first_certain_post_s=.02)
    lost=observe(100)
    assert lost['summary']['usable']==lost['summary']['post_max']==0
    assert lost['summary']['first_possible_post_s'] is lost['summary']['first_certain_post_s'] is None
    assert lost['columns']['release_read_phase'].tolist()==[0,0,1,1]
    assert not lost['columns']['release_post_valid'].any()
    for suffix in ('min_s','max_s','phase'):
        assert lost['columns']['release_signal_'+suffix].count()==0
    assert observe(100,faults=False)['columns']['release_signal_phase'].tolist()==[0,0,1,1]


def test_nominal_reuse_and_zero_compatibility(monkeypatch):
    data=dict(seconds=8,fs=50,compare='fluid',noise=.01,spikes=.02,gaps=.08)
    ref=run(data)
    assert ref['losses'] and 'release' not in ref['magnetic']
    def forbidden(*args,**kwargs):
        pytest.fail('Changing the alignment window must reuse the existing mechanical solve.')
    monkeypatch.setattr(twin.forward,'simulate_with_memory',forbidden)
    assert run(dict(data,magnetic=dict(release_early_ms=0,release_late_ms=0)))==ref
    c=twin.config(dict(data,magnetic=dict(release_early_ms=.001,release_late_ms=25)))
    r=run(c)
    assert r['bank_support']['release_scope']==twin_release.SCOPE
    for key in ('stats','compare_stats','convergence','sensitivity','warnings','field_profile',
                'losses','bank_note','recording'):
        assert r[key]==ref[key]
    n=len(ref['columns'])
    assert r['columns'][:n]==ref['columns']
    for key in ('series','compare'):
        assert [row[:n] for row in r[key]]==ref[key]
    assert twin.solve(c,c['cp'],c['law'],16,48)[0].tolist()==r['series']


def test_combined_seeded_masks_replay_csv_and_restore(monkeypatch):
    mag=dict(orientation_peak_deg=-25,orientation_axis='X',orientation_hz=4,
             lateral_x_mm=3,lateral_y_mm=-4,lateral_hz=2,clipping=True,
             moment_am2=.01,limit_ut=15,drift_ut_per_s=[10.,-1.,0.],
             hand_peak_mm=-3,hand_duration_s=.5,hand_lead_s=.25,jitter_us=4000,
             conversion_hz=80,conversion_loss_pct=25)
    data=dict(seconds=2,fs=100,compare='law',recording='water_batch1_fault',
              noise=.02,spikes=.02,gaps=.08,offset=.01)
    ref=run(dict(data,magnetic=mag))
    r=run(dict(data,magnetic=dict(mag,release_early_ms=100,release_late_ms=35)))
    assert r['recording']==ref['recording']
    for key in ('drift','clipping','lateral','orientation','hand','jitter','conversions'):
        assert r['magnetic'][key]==ref['magnetic'][key]
    for original,result in [(ref,r),(ref['pre_release'],r['pre_release'])]:
        n=len(original['columns'])
        assert result['columns'][:n]==original['columns']
        assert [row[:n] for row in result['series']]==original['series']
        if 'compare' in original:
            assert [row[:n] for row in result['compare']]==original['compare']
    monkeypatch.setattr(twin_api,'result',lambda _:r)
    report=json.loads(twin_api.export('test','json').body)
    assert report['replay_sha256']==ref['recording']['hash'] and run(report['config'])==r
    metadata=report['magnetic']['release']
    assert report['version']==twin_release.VERSION and metadata['reference_version']==ref['version']
    assert metadata['origin']=='synthetic' and not metadata['qualified']
    assert metadata['attempt_clock']=='jitter_time_s' and metadata['signal_clock']=='conversion_time_s'
    rows=list(csv.DictReader(io.StringIO(twin_api.export('test','csv').body.decode())))
    assert len(rows)==602
    for group,label in [(rows[:200],'pre_release'),(rows[200:401],'base'),(rows[401:],'comparison')]:
        info=metadata[label]
        assert info['attempts']==len(group)
        assert info['usable']==sum(float(row['conversion_sensor_valid']) for row in group)
        assert info['post_min']==sum(float(row['release_post_valid']) for row in group)
        assert info['post_max']==info['post_min']+info['ambiguous']==info['usable']-info['before']
        for row in group:
            read=float(row['jitter_time_s'])
            assert float(row['release_read_min_s'])==pytest.approx(read-.035)
            assert float(row['release_read_max_s'])==pytest.approx(read+.1)
            if not float(row['conversion_sensor_valid']):
                assert not float(row['release_post_valid'])
                assert row['release_signal_min_s']==row['release_signal_max_s']==row['release_signal_phase']==''
                continue
            when=float(row['conversion_time_s'])
            assert float(row['release_signal_min_s'])==pytest.approx(when-.035)
            assert float(row['release_signal_max_s'])==pytest.approx(when+.1)
            expected=1 if when>=.035 else -1 if when<-.1 else 0
            assert float(row['release_signal_phase'])==expected
            assert bool(float(row['release_post_valid']))==(expected==1)
    print('Synthetic release [-100, +35] ms, 80 Hz conversions, 25% loss, jittered 100 Hz reads',metadata['base'])
