"""M8.6B accidental hand movement during a synthetic hold, before free release."""
import csv
import io
import json

import numpy as np
import pytest

from app import geometry, twin, twin_api
from test_m8_geometry import measured, profile


def run(data):
    return twin.run(twin.config(data),lambda *_:None)


def hold_rows(result):
    trace=result['pre_release']
    return [dict(zip(trace['columns'],row,strict=True)) for row in trace['series']]


@pytest.mark.parametrize('peak',[-4,4])
def test_signed_grip_and_centered_field(peak):
    mag=dict(hand_peak_mm=peak,hand_duration_s=1,hand_lead_s=.5,moment_am2=.01)
    r=run(dict(magnetic=mag,seconds=2,fs=100,compare='none'))
    h=r['magnetic']['hand']
    assert r['version']==r['magnetic']['observation_version']==twin.HAND_VERSION
    assert h['origin']=='synthetic' and not h['qualified']
    assert h['start_s']==-1.5 and h['return_s']==-.5 and h['release_s']==0
    assert h['inverse_status']=='unsupported' and h['bank_status']=='excluded'
    rows=hold_rows(r)
    assert len(rows)==h['samples']==h['valid_samples']==200
    assert h['moving_samples']==h['paired_moving_samples']==99
    assert h['sampled_peak_mm']==peak and h['peak_delta_normalized']>0
    for i,row in enumerate(rows):
        assert row['time_s']==(i-200)/100
        expected=peak*np.sin(np.pi*(i-50)/100)**2 if 50<i<150 else 0
        assert row['hand_shift_mm']==pytest.approx(expected,abs=1e-13)
        assert row['x_mm']==pytest.approx(12+expected)
        assert row['hand_distance_mm']==pytest.approx(56-expected)
        assert row['Bz_model_uT']==pytest.approx(.002/((56-expected)*.001)**3)
        assert row['Bx_model_uT']==row['By_model_uT']==0
    assert rows[50]['hand_shift_mm']==rows[150]['hand_shift_mm']==0
    assert rows[-1]['x_mm']==12 and r['series'][0][0]==0
    assert r['series'][0][1]==pytest.approx(rows[-1]['x_mm'],abs=1e-6)


@pytest.mark.parametrize('bad',[
    dict(hand_peak_mm=True),dict(hand_peak_mm='2'),dict(hand_peak_mm=float('nan')),
    dict(hand_peak_mm=45.01),dict(hand_peak_mm=-45.01),dict(hand_peak_mm=23),
    dict(hand_duration_s=0),dict(hand_duration_s=.079),dict(hand_duration_s=True),
    dict(hand_lead_s=None),dict(hand_lead_s=-.01),dict(hand_lead_s=float('inf')),
    dict(hand_duration_s=1.51,hand_lead_s=.5)])
def test_bad_peak_timing_and_continuous_travel(bad):
    with pytest.raises(ValueError,match='[Hh]and'):
        twin.config(dict(fs=50,magnetic={'hand_peak_mm':1,**bad}))


def test_fractional_grid_minimum_duration_and_release_boundary():
    mag=dict(hand_peak_mm=2,hand_duration_s=.08,hand_lead_s=.01)
    r=run(dict(fs=50,seconds=2,magnetic=mag))
    h=r['magnetic']['hand']
    assert h['sampled_peak_mm']<2 and h['moving_samples']==4
    assert h['closest_mm']==54 and min(row['hand_distance_mm'] for row in hold_rows(r))>54
    # Full window and zero final dwell are allowed. Time zero belongs only to free motion.
    mag.update(hand_duration_s=2,hand_lead_s=0)
    r=run(dict(fs=50,seconds=2,magnetic=mag))
    assert r['magnetic']['hand']['start_s']==-2 and r['magnetic']['hand']['return_s']==0
    assert hold_rows(r)[0]['hand_shift_mm']==0 and hold_rows(r)[-1]['time_s']==-.02
    assert r['series'][0][0]==0 and r['series'][0][1]==pytest.approx(12)


def test_continuous_limits_include_measured_setup_and_source(profile):
    rig=measured(sensor_mm=6)
    p=rig['placement']
    data=dict(setup=rig['id'],clearance_mm=100,sensor_mm=0)
    with pytest.raises(ValueError,match='travel limit'):
        twin.config(dict(data,magnetic=dict(hand_peak_mm=p['down_limit_mm']-12)))
    c=twin.config(dict(data,magnetic=dict(hand_peak_mm=p['down_limit_mm']-12.25)))
    assert c['minimum_clearance_mm']==pytest.approx(.25)
    assert c['sensor_mm']==6 and twin.config(c)==c
    with pytest.raises(ValueError,match='travel limit'):
        geometry.hand_clearance(c,-c['up_limit_mm']-12)
    # A hypothetical placement reaches tangency inside the excursion, between safe endpoints.
    with pytest.raises(ValueError,match='source envelope'):
        geometry.hand_clearance(dict(c,sensor_mm=2,axial_mm=14,magnet_radius_mm=2),4)


def test_relative_units_and_drift_anchored_at_release():
    mag=dict(hand_peak_mm=2,hand_duration_s=.4,hand_lead_s=.5,drift_normalized_per_s=[.1,-.2,0])
    r=run(dict(seconds=2,fs=50,compare='none',magnetic=mag))
    assert not any('uT' in k for k in r['pre_release']['columns'])
    for row in hold_rows(r):
        assert row['Bx_normalized']==row['Bx_drift_normalized']==.1*row['time_s']
        assert row['By_normalized']==row['By_drift_normalized']==-.2*row['time_s']
    assert r['series'][0][r['columns'].index('Bx_drift_normalized')]==0
    assert r['magnetic']['hand']['post_release_version']==twin.DRIFT_VERSION


def test_drift_cannot_revalidate_nominal_saturation_and_gaps_stay_missing():
    mag=dict(moment_am2=.01,hand_peak_mm=5,hand_duration_s=.4,hand_lead_s=.3,
             limit_ut=13,drift_ut_per_s=[0,0,6],clipping=True)
    r=run(dict(seconds=2,fs=50,compare='none',magnetic=mag,gaps=.08))
    rows=hold_rows(r)
    peak=rows[75]
    assert peak['time_s']==-.5 and peak['Bz_model_uT']>13
    assert peak['Bz_clipped_uT']==pytest.approx(peak['Bz_model_uT']-3)
    assert peak['drift_in_range']==1 and peak['sensor_valid']==0
    assert r['magnetic']['hand']['clipping']['missing']==8
    for row in rows[33:41]:
        assert row['sensor_valid']==0
        assert row['Bz_clipped_uT'] is None and row['Bz_limit_state'] is None
    # A short movement entirely inside a gap has no usable paired change.
    mag.update(hand_duration_s=.08,hand_lead_s=1.22)
    r=run(dict(seconds=2,fs=50,compare='none',magnetic=mag,gaps=.08))
    h=r['magnetic']['hand']
    assert h['moving_samples']==3 and h['paired_moving_samples']==0 and h['peak_delta_normalized'] is None
    json.dumps(r,allow_nan=False)


def test_reuse_unchanged_mechanics_and_post_release_bank(monkeypatch):
    data=dict(seconds=8,fs=50,noise=.02,gaps=.08,spikes=.02,compare='fluid')
    ref=run(data)
    assert ref['losses'] and 'pre_release' not in ref
    def forbidden(*args,**kwargs):
        pytest.fail('A pre-release hand excursion cannot require new free dynamics.')
    monkeypatch.setattr(twin.forward,'simulate_with_memory',forbidden)
    assert run(dict(data,magnetic=dict(hand_peak_mm=0,hand_duration_s=.9,hand_lead_s=1)))==ref
    r=run(dict(data,magnetic=dict(hand_peak_mm=-2)))
    for key in ('columns','series','compare','field_profile','stats','compare_stats','convergence',
                'sensitivity','bank_support','bank_note','losses','warnings'):
        assert r[key]==ref[key]
    assert r['magnetic']['hand']['bank_status']=='excluded' and r['bank_support']['status']=='projected'


def test_full_scenario_determinism_replay_and_exports(monkeypatch):
    mag=dict(orientation_peak_deg=-25,orientation_axis='X',orientation_hz=4,
             lateral_x_mm=3,lateral_y_mm=-4,lateral_hz=2,clipping=True,
             moment_am2=.01,limit_ut=15,drift_ut_per_s=[10.,-1.,0.])
    data=dict(seconds=2,fs=50,compare='law',recording='water_batch1_fault',
              noise=.02,spikes=.02,gaps=.08,offset=.01)
    ref=run(dict(data,magnetic=mag))
    mag.update(hand_peak_mm=-3,hand_duration_s=.5,hand_lead_s=.25)
    r=run(dict(data,magnetic=mag))
    for key in ('columns','series','compare','stats','compare_stats','recording','bank_support'):
        assert r[key]==ref[key]
    for key in ('lateral','orientation','drift','clipping'):
        assert r['magnetic'][key]==ref['magnetic'][key]
    assert r['magnetic']['hand']['post_release_version']==ref['version']
    monkeypatch.setattr(twin_api,'result',lambda _:r)
    report=json.loads(twin_api.export('test','json').body)
    assert report['replay_sha256']==ref['recording']['hash']
    assert run(report['config'])==r
    export=list(csv.DictReader(io.StringIO(twin_api.export('test','csv').body.decode())))
    assert len(export)==302
    for i,row in enumerate(export[:100]):
        assert row['scenario']=='pre_release' and float(row['time_s'])==(i-100)/50
        assert row['velocity_m_s']==row['spring_N']==row['orientation_angle_deg']==row['lateral_x_mm']==''
        assert float(row['hand_shift_mm'])==pytest.approx(float(row['x_mm'])-12)
        assert float(row['Bx_drift_uT'])==10*float(row['time_s'])
        if 33<=i<41:
            assert row['Bx_clipped_uT']==row['Bx_limit_state']=='' and float(row['sensor_valid'])==0
        else:
            assert float(row['Bx_clipped_uT'])==max(-15,10*float(row['time_s']))
    for start,label in [(100,'base'),(201,'comparison')]:
        assert export[start]['scenario']==label and float(export[start]['time_s'])==0
        assert export[start]['hand_shift_mm']==export[start]['hand_distance_mm']==''
    assert float(export[0]['Bx_limit_state'])==-1 and float(export[0]['sensor_valid'])==0
    h=report['magnetic']['hand']
    print('Synthetic common hold, unchanged free series and replay, valid rows',h['valid_samples'],
          'moving pairs',h['paired_moving_samples'],'peak normalized change',h['peak_delta_normalized'],h['clipping'])
