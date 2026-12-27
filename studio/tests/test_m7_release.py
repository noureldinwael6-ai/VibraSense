"""Commissioning package safeguards and actual overlap with software serial input."""
import asyncio
from pathlib import Path
import sys
import threading

import pytest
from app import capacity,storage
from app.m2 import service
from app.m5 import runtime
from test_m1_acquisition import lab,experiment,release


def test_cpu_budget(monkeypatch):
    monkeypatch.setattr(runtime,'available_mb',lambda:4096)
    monkeypatch.delenv('VIBRASENSE_OFFLINE',raising=False)
    async def run():
        return [e async for e in runtime.select_tools(None,'','')]
    with capacity.heavy():
        with pytest.raises(ValueError,match='Another model'):
            with capacity.heavy():
                pytest.fail('busy slot granted')
        assert 'busy' in asyncio.run(run())[0]['message']
    assert not capacity.slot.locked()
    def unavailable(**kwargs):
        raise OSError('Local client construction failed')
    monkeypatch.setattr(runtime.httpx,'AsyncClient',unavailable)
    assert 'unavailable' in asyncio.run(run())[0]['message']
    assert not capacity.slot.locked()
    monkeypatch.setenv('VIBRASENSE_OFFLINE','1')
    assert 'disabled' in asyncio.run(run())[0]['message']


def test_offline_guard(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from run_studio import offline_only
    offline_only('socket.connect',(None,('127.0.0.1',50000)))
    for event,args in [('connect',(None,('127.0.0.1',11434))),
                       ('getaddrinfo',('example.org',443)),('sendto',(None,('192.0.2.1',80)))]:
        with pytest.raises(PermissionError):
            offline_only('socket.'+event,args)


def test_capture_during_analysis(lab,monkeypatch):
    host,port=lab
    started,go=threading.Event(),threading.Event()
    compare=service.compare
    def overlap(c):
        started.set()
        assert go.wait(30)
        return compare(c)
    monkeypatch.setattr(service,'compare',overlap)
    job=service.start(service.Request(recording=service.EXAMPLE))
    try:
        assert started.wait(5)
        trial=release(host,experiment())
        assert trial['accepted'] and len(port.threads)==1
        assert service.find(job['id'])['status']=='running'
    finally:
        go.set()
        service.pool.submit(lambda:None).result(45)
    result=service.find(job['id'])
    assert result['status']=='done',result
    assert result['prefix'].is_relative_to(storage.HOME/'replay_analysis')
    assert storage.get_trial(trial['id'])['accepted']
