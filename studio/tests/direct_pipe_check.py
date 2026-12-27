"""Opt-in offline capture, release review and export regression.

Set VS_DESKTOP_SKETCH to a fresh desktop build of tools/m8/raw_firmware.cpp.
From studio run python -m pytest -q tests/direct_pipe_check.py.
Both the magnetic input and probe are synthetic. No COM port is used.
"""
import zipfile
import pytest
from io import BytesIO

from fastapi.testclient import TestClient
from app import device, storage, server
from app.bench import service
from app.exhibition import simulation as sim
from test_m1_acquisition import lab
from test_hold2 import sketch
from test_four import start, automatic_setup


@pytest.mark.parametrize('guided',[False,True])
def test_record_from_pc_cues_to_export(sketch,monkeypatch,guided):
    host,port=sketch
    monkeypatch.setattr(device,'DEVICE',host)
    monkeypatch.setattr(server,'DEVICE',host)
    monkeypatch.setattr(service,'DEVICE',host)
    client=TestClient(server.app)
    send=port.write
    # All '@' packets go to the C++ test pipe only. The production sketch is unchanged.
    def refresh():
        send(b'?5 6 1250 2550 3800\n')
        send(b'!2\n')
        send(b'@\n')
        st=host.poll(force=True)
        assert st['device']['temp']==20 and st['sensor_state']=='ready',st['device']
    refresh()
    plan=(automatic_setup() if guided else start()).model_dump()
    def post(path,body):
        out=client.post('/api/'+path,json=body)
        assert out.is_success,out.text[:320]
        return out.json()
    eid=post('exhibition/direct',plan)['id']
    rows=sim.generate(sim.Scenario())[0]
    trials=[]
    for i,(_,x,_,_) in enumerate(rows):
        refresh()
        post('reset-step',dict(experiment_id=eid))
        post('mode',dict(mode='unknown'))
        tick=0
        requested=set()
        def write(data):
            nonlocal tick
            if b'|RAW1|EVID1|' in data:
                if guided:
                    raw=host.state()['raw']
                    step=raw['steps']['stage']
                    if step not in requested and tick>=340 and step in ('stretch','ready'):
                        assert raw['steps']['equilibrium']==sim.REST.tolist()
                        auto=i==1
                        if step=='ready':
                            assert not auto and raw['steps']['stretch']
                        host.advance_motion(dict(experiment_id=eid,boot_id=raw['boot_id'],
                            recording_id=raw['recording_id'],measured_mm=30,auto_release=auto,
                            action='stretch' if step=='stretch' else 'release'))
                        requested.add(step)
                for _ in range(20):
                    # 100 Hz. Hang freely for 2.6 s, hold to 6 s, then play
                    # the generated signal (its first 30 samples precede release).
                    idx=tick-600+30
                    a,b,c=(sim.REST if tick<260 or idx>=len(x) else x[max(0,idx)])
                    send(f'?5 6 {int(a)} {int(b)} {int(c)}\n'.encode())
                    send(b'!1\n')
                    tick+=1
            if b'|RAW1|CONFIG|' in data:
                send(b'@\n')
            return send(data)
        port.write=write
        reply=post('motion',dict(experiment_id=eid,continuous=True,
                                  **({'guided':True} if guided else {'measured_mm':30})))
        assert reply['state']['pc_release']
        host.owner.submit(lambda:None).result(timeout=70)
        assert host.last_trial, host.last_error
        if guided:
            assert requested==({'stretch'} if i==1 else {'stretch','ready'})
        tid=host.last_trial
        trials.append(tid)
        port.write=send
        trial=storage.get_trial(tid)
        m=trial['analysis'].get('motion',{})
        print('Trial',i+1,'ticks',tick, {k:m.get(k) for k in ('usable','rest_xyz','hold_xyz','probe_c','measured_mm','cue_s','release_s','message')},flush=True)
        assert m.get('usable'),trial['reason']
        assert m['probe_c']==[20.,20.]
        assert m['measured_mm']==30 and abs(m['release_s']-6)<.16
        assert m['rest_xyz']==sim.REST.tolist() and m['hold_xyz']!=m['rest_xyz']
        assert 2.6<m['cue_s']<6
        result=post('exhibition/review/'+eid,dict(trial=tid,free_release=True,trial_name='Pipe QA '+str(i+1)))
        assert not result['reviews'][-1]['reasons'],result['reviews'][-1]['reasons']
        if i<2:assert not result['prediction']
    p=result['prediction']
    print('Comparison',p['mode'],p['reason'],p['research_cP'],p['direct'].get('estimate'),flush=True)
    assert p['mode']=='oscillation' and p['research_cP']>0
    assert abs(p['research_cSt']*843/1000-p['research_cP'])<1e-8
    assert p['direct']['nearest']['name']=='Sunflower cooking oil'
    assert p['measured_cP'] is None and not p['approved']
    assert p['trials']==trials
    storage.init()
    history=client.get('/api/exhibition/records').json()['records'][0]
    assert [t['id'] for t in history['trials']]==trials
    assert [t['name'] for t in history['trials']]==['Pipe QA 1','Pipe QA 2','Pipe QA 3']
    assert client.get('/api/exhibition/session/'+eid).json()['prediction']['lock_hash']==p['lock_hash']
    with zipfile.ZipFile(BytesIO(client.get('/api/experiments/'+eid+'/export').content)) as z:
        assert not z.testzip()
        for tid in trials:assert tid+'/raw.csv' in z.namelist()
        assert 'Pipe QA 3' in z.read('direct_releases.csv').decode()
        assert 'Sunflower cooking oil' in z.read('direct_models.csv').decode()
        assert p['lock_hash'] in z.read('exhibition.json').decode()
