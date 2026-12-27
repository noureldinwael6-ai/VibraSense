"""Desktop sketch, no USB or physical sensor."""
import math
from app import storage
from test_m1_acquisition import lab, experiment
from test_hold2 import sketch


def test_continuous_late_return(sketch):
    device,port=sketch
    send=port.write
    ticks=0
    def write(data):
        nonlocal ticks
        if b'|RAW1|EVID1|' in data:
            for _ in range(4):
                t=ticks/100
                z=0 if t<2.6 else 2500 if t<6 else 2500*math.cos(9*(t-6))*math.exp(-.23*(t-6))
                send(f'?5 6 2100 3400 {round(7000+z)}\n'.encode())
                send(b'!5\n')
                ticks+=5
        return send(data)
    port.write=write
    eid=experiment('unknown',release_mm=30,post_seconds=10)
    assert device.start_motion(eid,None,True)['state']['pc_release']
    device.owner.submit(lambda:None).result(timeout=32)
    assert device.last_trial,device.last_error
    t=storage.get_trial(device.last_trial)
    assert not t['accepted']
    m=t['analysis']['motion']
    assert m['measured_mm'] is None and m['usable'],m
    assert 3<=m['cue_s']<5 and abs(m['release_s']-6)<.16
