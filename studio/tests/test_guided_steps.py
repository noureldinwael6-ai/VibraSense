"""Exercise the actual owner and archive via a desktop sketch and simulated XYZ only."""
import json
import math
from pathlib import Path
import time
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import adaptive, server, storage
from app.exhibition import direct
from test_four import automatic_setup, state
from test_hold2 import sketch
from test_m1_acquisition import lab
from test_trial_recovery import wire


def replay():
    run = adaptive.Run(dict(id='offline',metadata={}), {'positive_mm':None}, 'FLOW', None,
                       'synthetic', guided=True)
    limits = SimpleNamespace(reason=None,release=lambda at:None,plan=run.plan)
    host = SimpleNamespace(stop=Event(),_raw_limits=limits)
    j = SimpleNamespace(next=0,codec=SimpleNamespace(iter_unpack=lambda payload:payload),
                        settings=dict(configuration_matches=True),event=lambda *args:None)

    def feed(level, n=20, command=None, valid=True):
        packet=wire([level]*(j.next+n))[j.next:]
        if not valid:
            packet=[(*row[:4],3,3,6) for row in packet]
        j.next+=n
        j.last_tick=packet[-1][0]
        board=SimpleNamespace(count=n,payload=packet,tail=j.next,state='LIVE')
        run.update(host,j,board,command)

    feed(0,220)
    assert run.stage=='stretch'
    return run,feed


def test_no_shortcuts_on_timeout_or_wrong_hold():
    run,feed=replay()
    feed(1,3500)  # The previous whole-flow timeout was 30 s.
    assert not run.finish_reason and run.stage=='stretch' and run.cue is None
    assert 'stretch' not in run.refs and run.refs['positive_mm'] is None
    feed(0,command=dict(action='stretch',auto_release=False,mm=30))
    feed(0,100)
    assert run.stage=='checking' and 'stretch' not in run.refs
    feed(1,100)
    assert run.stage=='ready'
    feed(1,4600)
    assert run.cue is None and run.finish_reason=='NO_RELEASE_REQUEST'


def test_require_fresh_hold_and_recheck_on_record():
    run,feed=replay()
    feed(1,command=dict(action='stretch',auto_release=False,mm=30))
    feed(1,40)
    feed(1,10,valid=False)
    feed(1,40)
    assert run.stage=='checking'
    feed(1)
    assert run.stage=='ready'
    feed(1.18,100,command=dict(action='release'))
    assert run.stage=='arming' and run.cue is None
    feed(1,100)
    assert run.stage=='cue'
    assert run.refs['stretch'][:3]==[100,3500,9500]


def test_slip_after_saved_stretch_still_records_decay():
    run,feed=replay()
    feed(1,command=dict(action='stretch',auto_release=False,mm=30))
    feed(1,100)
    assert run.stage=='ready'
    feed(0)
    assert run.cue is None and run.detected is not None and run.stage=='decay'
    assert run.refs['observed_plateau'][:3]==run.refs['stretch'][:3]


def test_ordered_recording(sketch, monkeypatch):
    host, port = sketch
    monkeypatch.setattr(server, 'DEVICE', host)
    client = TestClient(server.app)
    eid = direct.create(automatic_setup(), state())['id']
    send = port.write
    level, released, count = 0, None, 0

    def write(data):
        nonlocal count
        if b'|RAW1|EVID1|' in data:
            for _ in range(20):
                if released is not None:
                    t = (count-released)/100
                    z = 2500*math.cos(8.75*t)*math.exp(-.35*t)
                else:
                    z = level
                send(f'?5 6 {round(2100+.41*z)} {round(3400-.22*z)} {round(7000+z)}\n'.encode())
                send(b'!1\n')
                count += 1
        return send(data)

    port.write = write
    def wait(stage, after=0):
        end = time.monotonic()+14
        while time.monotonic()<end:
            st = host.state()
            assert st['busy'], st['last_error']
            raw = st['raw']
            if (raw['steps']['stage']==stage and raw['saved']>=after
                    and raw['saved']==raw['produced']):
                return raw
            time.sleep(.03)
        pytest.fail(str((st['capture_message'], raw.get('steps'), count)))

    def step(action, **changes):
        return client.post('/api/motion/step', json=dict({**key, 'action':action}, **changes))

    plan = dict(experiment_id=eid, continuous=True, guided=True)
    assert client.post('/api/motion',json=dict(plan,measured_mm=30)).status_code==400
    start = client.post('/api/motion', json=plan)
    assert start.status_code==200, start.text
    raw = start.json()['state']['raw']
    key = dict(experiment_id=eid,boot_id=raw['boot_id'],recording_id=raw['recording_id'])
    try:
        assert step('release').status_code==400
        assert step('stretch',measured_mm=30).status_code==400
        rest = wait('stretch')
        assert rest['steps']['equilibrium']==[2100,3400,7000]
        level = 1150
        wait('stretch',count+160)  # Long pause halfway down is not a stretch.
        level = 0
        wait('stretch',count+100)  # A correction is not the release either.
        level = 2500
        wait('stretch',count+160)
        assert step('release').status_code==400
        assert step('stretch',measured_mm=27).status_code==400
        assert step('stretch',measured_mm=30,recording_id=key['recording_id']+1).status_code==400
        assert step('stretch',measured_mm=30,experiment_id='another sample').status_code==400
        assert step('stretch',measured_mm=30).status_code==200
        ready = wait('ready')
        assert ready['steps']['stretch']==[3125,2850,9500]
        wait('ready',count+100)
        assert step('stretch',measured_mm=30).status_code==400
        assert step('release').status_code==200
        wait('cue')
        assert step('release').status_code==400
        released = count
        wait('decay')
        host.owner.submit(lambda:None).result(timeout=95)
    finally:
        if host.busy:
            host.cancel()
    assert host.last_trial, host.last_error
    trial = storage.get_trial(host.last_trial)
    path = Path(trial['folder'])
    meta = json.loads((path/'metadata.json').read_bytes())
    assert meta['reason']=='RAW_HOLD_DONE'
    assert meta['stretch_mm']==30
    refs = meta['references']
    assert refs['rest_window'][1] < refs['stretch_window'][0] < refs['stretch_window'][1] <= refs['hold_window'][1]
    assert refs['eq'][:3]==rest['steps']['equilibrium'] and refs['stretch'][:3]==ready['steps']['stretch']
    assert meta['raw_recording']['stop_reason']=='POST_MARK'
    assert len((path/'raw.csv').read_bytes().splitlines())==meta['count']+1
    assert meta['count']-released>=1900
    motion = trial['analysis']['motion']
    assert motion['usable'], motion
    assert motion['release_s']==pytest.approx(released/100,abs=.14)
    assert step('release').status_code==400
