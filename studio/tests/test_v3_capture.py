import os, math, json
import pytest
from pathlib import Path
from app import storage
from app.bench import service, catalog

# This fixture exercises the acquisition owner and sketch over pipes. No serial device.
from test_hold2 import sketch
from test_m1_acquisition import experiment, lab


def test_pc_capture_to_v3(sketch):
    device,port=sketch
    send=port.write
    ticks=0
    def write(data):
        nonlocal ticks
        if b'|RAW1|EVID1|' in data:
            # Supply 20 distinct 10 ms samples. A 50 ms staircase marked fresh
            # creates spurious residual jumps and fails the disturbance check.
            for _ in range(20):
                t=ticks/100
                z=0 if t<2.6 else 2500 if t<6 else 2500*math.cos(8.75*(t-6))*math.exp(-.23*(t-6))
                send(f'?5 6 {round(2100+.41*z)} {round(3400-.22*z)} {round(7000+z)}\n'.encode())
                send(b'!1\n')
                ticks+=1
        return send(data)
    port.write=write
    eid=experiment('unknown',release_mm=30,post_seconds=20,apparatus='measured-60g')
    assert device.start_motion(eid,None,True)['state']['pc_release']
    # The PC now reserves 32 s for the guided hold and up to 60 s after release.
    # Allow final journal drain and fitting before tearing down the pipe.
    device.owner.submit(lambda:None).result(timeout=32+60+15)
    assert device.last_trial,device.last_error
    t=storage.get_trial(device.last_trial)
    assert not t['accepted']
    before=(Path(t['folder'])/'raw.csv').read_bytes()
    meta=json.loads((Path(t['folder'])/'metadata.json').read_bytes())
    capture=meta['raw_recording']
    assert capture['stop_reason']=='POST_MARK' and capture['end_reason']=='USER'
    assert 20<=capture['adaptive_post_s']<=60
    assert capture['elapsed_s']>=capture['adaptive_post_s']
    assert len(before.splitlines())==meta['count']+1
    assert t['analysis']['damping']['regime']=='under'
    assert t['analysis']['damping']['fresh_hz']==pytest.approx(100)
    k=catalog.live(eid)[0]
    assert catalog.live(eid)==[k]
    # The normal measurement path works offline and requires no private import.
    u=service.report(dict(key=k))['unified']
    assert u['status']=='research_only',str(u)[:420]
    assert u['usable']==1 and u['dynamic_cP']>0 and not u['validated']
    assert u['estimate_cP'] is None and u['records'][0]['original']=='Excluded'
    if os.getenv('VS_V3'):
        # Isolated test calibration comes from a separate set of measured sources.
        f=Path(__file__).resolve().parents[2]/'Private results/Water-57a47cb/Water-only-v1.vscal.json'
        if f.exists():
            owner=catalog.restore(f.read_bytes())
            r=service.report(dict(key=k,owner=owner))
            assert r['v3']['status']=='diagnostic',str(r['v3'])[:310]
            assert r['v3']['physical_cP'] is None and r['v3']['accepted']>=3
            assert abs(r['v3']['release_s']-6)<.16
    assert (Path(t['folder'])/'raw.csv').read_bytes()==before
