"""Windows release checks. Virtual protocols and isolated storage only."""
import asyncio
import threading
from types import SimpleNamespace

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
import json
import numpy as np
import pytest
from app import capacity, recording_limits, storage, raw_recording
from app.exhibition import api, simulation as sim, frozen, distributions, controls, studies
from app.exhibition.jobs import cancellable
from app.exhibition.rig import passive
from engines.v6 import raw1


def test_commit_deadline_and_stall_recovery():
    c=recording_limits.PullClock()
    assert c.wait(1,20)==0
    c.begin(1)
    c.stored(SimpleNamespace(base=0,tail=12),1.03,1.07)
    assert c.wait(1.07,2)==pytest.approx(.02)
    assert c.wait(1.07,.01)==.01
    assert c.wait(1.16,3)==0
    c.begin(1.17)
    c.stored(SimpleNamespace(base=12,tail=75),1.2,1.81)
    assert c.wait(1.81,1)==0
    assert c.report()["gaps_over_500ms"]==1
    assert c.report()["max_write_s"]==pytest.approx(.61)
    assert c.report()["peak_snapshot_rows"]==63
    c.begin(2)
    assert c.wait(2,3)<.09


@pytest.mark.parametrize("op",["PULL","EVID1","STOP"])
def test_retries_preserve_cursor(op,monkeypatch):
    calls=[]
    def request(*args,**kw):
        calls.append((args,kw["timeout"]))
        raise raw1.ProtocolError("missing reply")
    monkeypatch.setattr(raw1.time,"sleep",lambda t:None)
    with pytest.raises(raw1.ProtocolError):
        raw1.exchange(SimpleNamespace(request=request),op,23,17,41)
    assert len(calls)==3 and {v for v,t in calls}=={("RAW1",op,23,17,41)}
    assert [t for v,t in calls]==[.7 if op=="STOP" else .36,.7,.7]


def test_wal_reopen_and_no_ack_past_failed_write(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,'HOME',tmp_path)
    j=raw_recording.Journal(91,1,"TEST","VS5")
    try:
        assert j.db.execute("PRAGMA synchronous").fetchone()[0]==2
        frame=raw1.Frame(91,1,'LIVE','RUN',0,1,raw1.SAMPLE.pack(1,-33,0,4,1,1))
        j.append(frame)
        assert recording_limits.journal_bytes(j.folder)>(j.folder/'journal.sqlite3').stat().st_size
        reader=raw_recording.Journal(91,1,"TEST","VS5")
        try:
            assert reader.next==1 and list(reader.packets())==[(0,frame.payload)]
        finally:
            reader.close()
        j.db.execute("PRAGMA query_only=1")
        with pytest.raises(raw_recording.sqlite3.OperationalError):
            j.append(raw1.Frame(91,1,'LIVE','RUN',1,2,frame.payload))
        assert j.next==1
    finally:
        j.close()


@pytest.mark.parametrize("tau",[.005,.12,.23,.57,2.5])
def test_passive_root_and_convergence(tau):
    w=8.71
    t=np.arange(1801)/100
    assert np.max(abs(passive(w,tau)-sim.displacement(t,w,tau)))<1e-5
    expected=sim.integrate(t[:201],w,tau,.002,.025,.012,.25,step=.002)
    diffs=[np.max(abs(passive(w,tau,.002,.025,.012,.25,steps=n)[:201]-expected)) for n in (2,4,12)]
    assert diffs[-1]<1e-6 and diffs[-1]<diffs[0]


def test_fit_and_temperature():
    f=distributions.fit()
    assert (f["rigs"],f["usable"],f["excluded"])==(306,194,112)
    assert 98<f["effective"]<99 and len(f["ranked"])==306
    assert sum(m["weight"] for m in f["ranked"])==pytest.approx(1)
    assert all(m.get("reason") for m in f["ranked"][-112:])
    ref=distributions.condition_at(5)
    assert len(distributions.properties())==198 and ref["fluid"]=="Water"
    assert distributions.condition_at(5,21)["cp"]<ref["cp"]
    with pytest.raises(ValueError):
        distributions.condition_at(5,-200)


@pytest.mark.parametrize("family",["fitted","memory","curve","transport","shift","dry","catalog"])
def test_simulation_and_separation(family):
    spec=sim.Scenario(family=family)
    out=sim.run(spec)
    json.dumps(jsonable_encoder(out),allow_nan=False)
    p=out["prediction"]
    assert p["measured_cP"] is None and not p["approved"] and not p["training_eligible"]
    assert len(out["cases"])==1
    if family=="dry":
        assert not p["research_cP"]
    assert sim.generate(spec)[0][0][1].tolist()==sim.generate(spec)[0][0][1].tolist()


def test_overlay_bias_and_truth_blindness(monkeypatch):
    obs,rho,target=sim.generate(sim.Scenario())
    first=sim.run(sim.Scenario(),obs[0])
    assert first["comparison"]["normalized_rms"]==pytest.approx(0)
    assert first["comparison"]["xyz_rms_counts"]==[0,0,0]
    monkeypatch.setattr(sim,"generate",lambda spec:(obs,rho,dict(dynamic_cP=8123)))
    alt=sim.run(sim.Scenario(cp=8123))
    assert alt["prediction"]==first["prediction"]
    assert alt["performance"]!=first["performance"]


def test_sensitivity_uses_same_density_draw_and_preserves_lock():
    p=sim.run(sim.Scenario())["prediction"]
    saved=json.dumps(p,sort_keys=True)
    b=sim.Budget(draws=16)
    out=sim.sensitivity(p,p["density_kg_m3"],b)
    assert out["values"][1]==pytest.approx([p["research_cP"],p["research_cSt"]])
    b=sim.Budget(draws=16,density=4,scale_pct=2,temperature=1,rho_per_c=-.4,cp_pct_per_c=-2)
    out=sim.sensitivity(p,p["density_kg_m3"],b)
    assert out["values"][2][0]>out["values"][0][0]
    assert out==sim.sensitivity(p,p["density_kg_m3"],b)
    assert json.dumps(p,sort_keys=True)==saved
    with pytest.raises(ValueError):
        sim.sensitivity(frozen.hold("missing"),1000,b)


@pytest.mark.parametrize("fault",sorted(sim.IMPOSED))
def test_confirmation_gate(fault):
    out=sim.run(sim.Scenario(fault=fault))
    assert out["prediction"]["research_cP"] is None
    assert out["performance"]["withheld"]==1


def test_grid_and_boundary_accounting():
    out=sim.run(sim.Scenario(design="grid",seed=36900))
    assert [r["target_cP"] for r in out["cases"]]==sim.LEVELS
    assert out["performance"]["cases"]==20
    assert 0<out["performance"]["returned"]<20
    outside=sim.run(sim.Scenario(design="outside",seed=11010))
    assert outside["performance"]["outside"]==12
    assert outside["performance"]["physical_approvals"]==0
    with pytest.raises(ValueError):
        sim.run(sim.Scenario(design="outside",mode="8"))


def test_disconnect_frees_worker(monkeypatch):
    entered=threading.Event()
    async def disconnected():
        return entered.is_set()
    def work(*args):
        entered.set()
        while True:
            sim.checkpoint()
    monkeypatch.setattr(sim,"run",work)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(asyncio.wait_for(api.simulate(sim.Scenario(),SimpleNamespace(is_disconnected=disconnected)),3))
    assert caught.value.status_code==409 and not capacity.slot.locked()


def test_stale_approval_cannot_be_reused(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,"HOME",tmp_path)
    storage.init()
    exp={"metadata":{"exhibition":{"setup_hash":"a","temperature_c":20}}}
    with storage.connect() as db:
        controls.registry(db)
        assert controls.current(db,exp,{"evidence_digest":controls.digest([])})
        assert not controls.current(db,exp,{"evidence_digest":"stale"})


def test_stalled_durable_write_keeps_ack_behind_and_drains(tmp_path,monkeypatch):
    """A forced storage pause exceeds the target. Preserve the evidence and report the gap."""
    import time
    from app import device
    from raw1_port import RawPort
    from test_m8_streaming import start,wait_for,finish,assert_saved
    monkeypatch.setattr(storage,"HOME",tmp_path)
    storage.init()
    port=RawPort()
    port.auto=12
    monkeypatch.setattr(device,"open_port",lambda name:port)
    entered=threading.Event()
    resume=threading.Event()
    real=raw_recording.Journal.append
    def slow(j,frame):
        if not entered.is_set():
            entered.set()
            assert resume.wait(7)
        real(j,frame)
    monkeypatch.setattr(raw_recording.Journal,"append",slow)
    host=device.DeviceManager()
    try:
        start(host)
        assert entered.wait(5)
        port.auto=0
        port.produce(240)
        time.sleep(2.4)
        assert port.first==0
        resume.set()
        wait_for(lambda:host.state()["raw"]["saved"]==len(port.rows))
        host.raw_stop(31,1)
        finish(host)
        meta=assert_saved(port)
        assert meta["host_timing"]["max_write_s"]>=2.39
        assert meta["host_timing"]["gaps_over_500ms"]>=1
    finally:
        resume.set()
        host.stop.set()
        host.owner.shutdown(wait=True)
        host.analysis.shutdown(wait=True)


@pytest.mark.parametrize("op",["PULL","EVID1","CLOSE"])
def test_fast_link_retry_charges_receipt_time(monkeypatch,op):
    clock=recording_limits.PullClock()
    for i in range(8):
        assert clock.reply_timeout()==.36
        clock.begin(i)
        clock.stored(SimpleNamespace(base=0,tail=9),i+.04,i+.06)
    calls=[]
    now=[10.]
    def missing(*args,**kw):
        calls.append((args,kw["timeout"]))
        raise raw1.ProtocolError("no reply")
    def log(*args):
        now[0]+=.08
    monkeypatch.setattr(raw1,"time",SimpleNamespace(monotonic=lambda:now[0],
                                                   sleep=lambda t:pytest.fail("double backoff")))
    with pytest.raises(raw1.ProtocolError):
        raw1.exchange(SimpleNamespace(request=missing),op,23,17,41,log,
                      data_timeout=clock.reply_timeout())
    assert [t for _,t in calls]==[.7 if op=="CLOSE" else .27,.7,.7]
    assert {args for args,_ in calls}=={("RAW1",op,23,17,41)}
    clock.begin(9)
    clock.stored(SimpleNamespace(base=0,tail=50),9.15,9.16)
    assert clock.reply_timeout()==.36
