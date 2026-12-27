"""Byte-level port fixtures only. Running these tests never opens serial hardware."""
from types import SimpleNamespace
import pytest
from intake import InspectionLink, inspect_port, perform, ROOT
import sys
sys.path.insert(0,str(ROOT/'studio/tests'))
from m1_port import BufferedPort


@pytest.mark.parametrize('version,caps',[('5.0',False),('5.1',False),('5.1',True)])
def test_queries_only(version,caps):
    p = BufferedPort(version,caps)
    p.rows = []
    r = {'messages':[]}
    assert inspect_port(p,r,0) == 'IDENTIFIED_ONLY'
    assert r['closed'] and r['identity']['firmware'] == version
    assert p.commands == [('HELLO',)] + ([('CAPS',)] if version=='5.1' else []) + [('STATUS',)]


@pytest.mark.parametrize('op',['UI','ARM','GET','EQ','RESET','REINIT','RESULT','VS1 HELLO'])
def test_deny_changes(op):
    p = BufferedPort()
    with pytest.raises(ValueError):
        InspectionLink(p).send(op)
    assert p.commands == []


@pytest.mark.parametrize('stage',['ARMED','RECORDING','DONE','IDLE'])
def test_buffer_guard(stage):
    p = BufferedPort()
    p.stage = stage
    r = {'messages':[]}
    result = inspect_port(p,r,0)
    assert result == ('ACTIVE_DEVICE_STOP' if stage in ('ARMED','RECORDING') else 'PRESERVE_BUFFER_STOP')
    assert r['closed'] and not any(cmd[0] in ('ARM','GET','UI') for cmd in p.commands)


def test_stop_legacy_stream():
    p = BufferedPort()
    p.buffer.extend(b'VS1,S,fixture\n')
    r = {'messages':[]}
    with pytest.raises(ValueError,match='VS1'):
        inspect_port(p,r,0)
    assert not p.commands and r['closed']


def test_changed_adapter(monkeypatch):
    import serial.tools.list_ports
    monkeypatch.setattr(serial.tools.list_ports,'comports',lambda:[SimpleNamespace(device='COM3',hwid='other')])
    monkeypatch.setattr('intake.open_port',lambda name:pytest.fail('opened a port'))
    with pytest.raises(ValueError,match='identity'):
        perform(SimpleNamespace(busy=False,link=None),'COM3','expected',{})
