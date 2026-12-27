"""Unified release gates. Use only disposable profiles and a synthetic serial stream."""
import asyncio

import pytest

from app import device, storage
from app.bench import service
from app.bench.unified import engine, mechanics
from app.m5 import runtime
from test_bench import lab
from test_fluid_match import recording
from test_learning import point
from test_m8_sensor import rig, ROWS
from test_m8_streaming import wait_for, finish
from tools.restore_studio import restore


def test_distinct_only_and_interpolation_plan():
    target=dict(point(2.5),role='unknown',reference_cp=None)
    refs=[point(x) for x in (1,2,3)]
    curve=mechanics.study(refs+refs,target)
    assert curve['missing_levels']==1 and curve['next_interval_cP']==[1,4]
    assert curve['suggested_standard_cP']==pytest.approx(2)
    assert not curve['validated'] and curve['comparison_cP'] is None
    curve=mechanics.study(refs+[point(4),point(5)],target)
    assert curve['ranking']==['log-log','linear']
    assert curve['selected_worst_relative_error']<1e-9
    assert curve['models'][0]['bias_fraction']>0 and curve['models'][0]['worst_level_cP']==4


def test_screening_stats_and_incompatible_temperatures():
    rows=[dict(diagnostic_cP=v,density_kg_m3=998,temperature_C=22,
               empirical_low=.5,empirical_high=2,inputs=dict(obs_path='normal'))
          for v in (.9,1,1.1)]
    summary=engine.pool(rows+[dict(status='incomplete')])
    assert summary['count']==3 and summary['mean_cP']==1
    assert summary['sample_sd_cP']==pytest.approx(.1) and summary['cv_percent']==pytest.approx(10)
    assert not summary['stable']
    rows[0]['temperature_C']=24
    assert engine.pool(rows)==dict(status='temperature_varies')


def test_stream_preview_and_full_backup(rig,tmp_path):
    host,port,client=rig
    host.raw_start(31,1)
    wait_for(lambda:host.state()['raw']['saved']==len(ROWS))
    status=host.state()['raw']
    assert 0<=status['packet_age_s']<2
    assert status['fresh_rows']==4 and status['seen_rows']==len(ROWS)
    assert status['preview'][-1][0]==pytest.approx(6.065536)
    assert status['preview'][-2][1:]==(None,None,None)
    assert client.get('/api/backup/full').status_code==409
    host.raw_stop(31,1)
    assert finish(host)['phase']=='connected'
    replay=storage.HOME/'replay_analysis'/'saved'/'fit.json'
    replay.parent.mkdir(parents=True)
    replay.write_text('{"decay":0.13}')
    first=storage.backup_all()
    second=storage.backup_all()
    assert first!=second and first.exists()
    dest=restore(second,tmp_path/'recovered')
    assert (dest/replay.relative_to(storage.HOME)).read_bytes()==replay.read_bytes()
    assert any((dest/'experiments'/'_raw1').rglob('journal.sqlite3'))
    with pytest.raises(FileExistsError):
        restore(first,dest)


def test_custom_question_is_record_bound(lab,monkeypatch):
    monkeypatch.setenv('VIBRASENSE_OFFLINE','1')
    uploaded=lab.post('/api/bench/import?name=blind.zip&role=unknown&apparatus=prototype-1',content=recording())
    assert uploaded.status_code==200
    key=uploaded.json()['preferred']
    data=dict(key=key,question='Which local research explains damping in water?')
    response=lab.post('/api/bench/result',json=data).json()
    assert response['cards'][0]['sources']
    assert response['cards'][0]['title']=='Local research'
    assert not response['unified']['validated']
    for q in [None,[],{},'','x'*321]:
        assert lab.post('/api/bench/result',json=dict(data,question=q)).status_code==400
    answer=lab.post('/api/bench/assistant',json=dict(data,id=response['id'],consent=True)).json()
    assert answer['event']=='fallback'
    assert lab.post('/api/bench/assistant',json=dict(data,id=response['id'],question='What next?',consent=True)).status_code==409
    assert 'screening_cv_percent' in service.table(response)


def test_recording_cancels_slow_inference():
    async def run():
        started,stopped=asyncio.Event(),asyncio.Event()
        async def waiting():
            try:
                started.set()
                await asyncio.sleep(20)
                yield {'event':'selection'}
            finally:
                stopped.set()
        async def consume():
            return [x async for x in runtime.during_idle(waiting(),host)]
        host=device.DeviceManager()
        try:
            task=asyncio.create_task(consume())
            await started.wait()
            host.busy_now=True
            result,=await asyncio.wait_for(task,2)
            assert result['event']=='fallback' and stopped.is_set()
        finally:
            host.owner.shutdown()
            host.analysis.shutdown()
    asyncio.run(run())
