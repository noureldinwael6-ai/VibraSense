"""PC-side recording recovery. No serial access or changes to archive decisions."""
import csv
import io
import json
import os
from pathlib import Path
from threading import Event
from types import SimpleNamespace as NS
import zipfile

import numpy as np
import pytest

from app import adaptive, storage
from app.bench import catalog, service
from test_m1_acquisition import experiment, lab


REST=[100,3500,7000,1,1,1]
HOLD=[100,3500,9500,1,1,1]


def wire(y):
    # Start near timer rollover. Each payload is a real 10 ms time step.
    return [((2**32-660000+i*10000)%2**32,100,3500,7000+round(2500*v),5,1,6)
            for i,v in enumerate(y)]


def play(rows,step='ARM',refs=None,chunk=9,exp=None,stop=False):
    if refs is None:
        refs={} if step=='FLOW' else dict(eq=REST,stretch=HOLD,positive_mm=30)
    run=adaptive.Run(exp or dict(id='test',metadata={}),refs,step,30,'offline replay')
    events=[]
    limits=NS(reason=None,release=lambda at:events.append('mark'),
              progress=lambda:dict(remaining_s=20),plan=run.plan)
    host=NS(stop=Event(),_raw_limits=limits)
    if stop:
        host.stop.set()
    j=NS(codec=NS(iter_unpack=lambda x:x),settings=dict(configuration_matches=True),
         event=lambda kind,text:events.append(kind),origin={})
    for i in range(0,len(rows),chunk):
        packet=rows[i:i+chunk]
        j.next=i+len(packet)
        j.last_tick=packet[-1][0]
        run.update(host,j,NS(count=len(packet),payload=packet,tail=j.next,state='LIVE'))
        if run.finish_reason:
            break
    assert host.stop.is_set()==stop
    j.packets=lambda:[(None,rows)]
    return run,j,events


def test_early_return_preserved_to_disk_and_reviewed(lab):
    eid=experiment('unknown',release_mm=30,post_seconds=20,apparatus='measured-60g')
    t=np.maximum(0,np.arange(3800)/100-1.15)
    rows=wire(np.cos(8.75*t)*np.exp(-.23*t))
    run,j,events=play(rows,exp=storage.get_experiment(eid))
    assert events==['mark','observed_return','adaptive_extension'] and run.cue is None
    assert 1.15<run.detected<1.7 and run.finish_reason is None and j.next==len(rows)
    run.collect(j,dict(boot_id=1,recording_id=1,sha256='a'*64,host_stop_reason='POST_MARK',end_reason='USER'))
    saved=run.save_release(dict(firmware='5.1'),None)
    folder=Path(saved['folder'])
    meta=json.loads((folder/'metadata.json').read_bytes())
    assert adaptive.observed_capture(meta) and meta['cue_s'] is None and not saved['accepted']
    assert meta['references']['stretch']==HOLD and meta['count']==len(rows)
    assert storage.get_trial(saved['id'])['analysis']['motion']['release_s']==pytest.approx(1.15,abs=.10)
    before=(folder/'raw.csv').read_bytes()
    key=catalog.live(eid)[0]
    result=service.report(dict(key=key))
    assert 'BEFORE_CUE' in result['trial']['flags'] and not result['trial']['eligible']
    u=result['unified']
    assert not u['validated'] and u['dynamic_cP']>0 and u['trial_review']['recovered']==1
    assert (folder/'raw.csv').read_bytes()==before
    assert not adaptive.observed_capture(dict(meta,operator_cancelled=True))
    assert not adaptive.observed_capture(dict(meta,raw_recording=dict(meta['raw_recording'],stop_reason='MANUAL')))


@pytest.mark.parametrize('step,expected', [('ARM','NO_HOLD'),('FLOW','NO_HOLD')])
def test_no_hold_timeout_is_not_a_user_cancel(step,expected):
    run,_,events=play(wire(np.zeros(3200)),step,chunk=20)
    assert not events and run.finish_reason==expected
    assert run.cue is None and run.detected is None


def test_delayed_hold_delayed_release_and_no_return():
    run,_,events=play(wire([0]*810+[1]*1050+[0]*350))
    assert 8<run.cue<10 and 18.6<run.detected<19.1
    assert run.plan['duration_s']>run.detected+60 and not run.finish_reason
    assert events==['computer_cue','mark','observed_return']
    run,_,events=play(wire([1]*1500))
    assert events==['computer_cue'] and run.finish_reason=='NO_RETURN'


def test_swinging_without_onset_and_false_triggers():
    run,_,events=play(wire(.3*np.cos(np.arange(1200)*.09)))
    assert events==['mark','observed_motion'] and run.motion_only and not run.cue
    for data in ([0]*300,[1]*96+[0]+[1]*45):
        run,_,events=play(wire(data))
        assert run.detected is None and not events
    rows=wire([1]*120+[0]*300)
    rows[119]=(*rows[119][:4],3,3,6)
    assert play(rows)[2]==[]  # no bridging a clipped tick
    assert play(wire([1]*120+[0]*300),stop=True)[2]==[]
    lateral=np.array([[100.,3500.,9500.]]*95+[[2600.,3500.,7000.]]*15)
    assert adaptive.early_return(lateral,np.array(REST[:3]),REST[3:],None) is None


def test_persistent_nearby_shift_only_cues_for_review():
    run,_,events=play(wire([1.15]*490+[0]*300))
    assert events==['computer_cue','mark','observed_return']
    assert run.cue>=4 and run.refs['cue_check']['mode']=='shifted_diagnostic'
    assert run.refs['stretch']==HOLD
    for level in (.60,1.3,-1.):
        other,_,events=play(wire([level]*500))
        assert not events and other.cue is None


def test_saved_archive_triggers():
    source=os.getenv('VS_UNKNOWN_ARCHIVE')
    if not source:
        pytest.skip('Set VS_UNKNOWN_ARCHIVE for private recordings')
    counts=[]
    for path in (Path(source),Path(source).with_name('vibrasense_d2606683_experiment.zip')):
        if not path.exists():
            continue
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if not name.endswith('/metadata.json'):
                    continue
                meta=json.loads(archive.read(name))
                data=archive.read(name.replace('metadata.json','raw.csv')).decode()
                rows=[(*map(int,r[1:]),6) for r in list(csv.reader(io.StringIO(data)))[1:]]
                run,j,events=play(rows,refs=meta['references'])
                assert j.next==len(rows) and not run.finish_reason and events.count('mark')==1
                assert run.motion_only==name.startswith('121eb12b')
                if name.startswith('4190f1fa'):
                    assert run.cue is None and 1.4<run.detected<1.8
                    assert events==['mark','observed_return']
                counts.append('swing' if run.motion_only else 'cue' if run.cue else 'early')
    assert len(counts) in (2,9)
    assert counts.count('early')>=1
