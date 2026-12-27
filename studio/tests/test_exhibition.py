"""Exhibition coverage, using only disposable profiles and generated device rows."""
import json
import gc
import weakref
from io import BytesIO
import zipfile
from pathlib import Path

import numpy as np
import pytest

from app import storage,motion
from app.exhibition import frozen, simulation as sim, controls, session, api
from app.bench.unified import damping


@pytest.fixture
def profile(tmp_path,monkeypatch):
    monkeypatch.setattr(storage,"HOME",tmp_path)
    storage.init()
    return tmp_path


def plan(**kw):
    return dict(profile="Blind sample",batch="lot X",operator="analyst",setup_revision="rig 3",
                density_source="weighed",temperature_c=20,temperature_uncertainty_c=.5,setup_checked=True,**kw)


def experiment():
    return storage.create_experiment(dict(kind="unknown",name="Blind X",density=843,density_uncertainty=2,
                                         release_mm=30,temperature=20,target_trials=3,exhibition=plan()))["id"]


def capture(eid,tr,cid):
    t,x,f,m=tr
    pad=120
    x=np.vstack([np.tile(x[0],(pad,1)),x]).astype(int)
    eq=sim.REST.tolist()+[6]*3
    meta=dict(identity=dict(boot_id=123,firmware="5.1",magnetometer=dict(configuration_matches=True,
                  profile="QMC5883L-compatible",range_gauss=8,sample_target_hz=100,odr_hz=200,mode="continuous")),reason="RAW_HOLD_DONE",capture_id=cid,
              protocol="VS5-RAW1-HOLD",count=len(x),references=dict(eq=eq,stretch=x[0].tolist()+[6]*3),
              stretch_mm=30,temp_start=20,temp_end=20,cue_s=1.49)
    rows=[[i,i*10000,*map(int,v),5,1] for i,v in enumerate(x)]
    result=motion.analyze(storage.get_experiment(eid),meta,rows)
    assert result[1]["motion"]["usable"],result[-1]
    assert result[1]["motion"]["decision_s"]>result[1]["motion"]["release_s"]
    return storage.save_trial(eid,"physical",meta,rows,*result,cid)["id"]


def test_record_to_export(profile):
    from app.server import export_experiment
    eid=experiment()
    ref=controls.Reference(source_class="estimated",source="provisional",custody="test",operator="QA",
                           cp=63,uncertainty_cp=10,temperature_c=20,independent=False,certified=False)
    with pytest.raises(ValueError):
        controls.attach(eid,ref)
    for i,tr in enumerate(sim.generate(sim.Scenario())[0]):
        tid=capture(eid,tr,str(i))
        review=session.Review(trial=tid,free_release=True)
        status=api.review(eid,review)
        assert not status["reviews"][-1]["reasons"]
        with pytest.raises(ValueError):
            session.review_next(eid,review)
    p=status["prediction"]
    assert p and p["research_cP"] and p["measured_cP"] is None
    assert not controls.attach(eid,ref)["candidate_only"]
    controls.update(eid)
    assert not api.status(eid)["candidate"]["eligible"]
    assert api.status(eid)["prediction"]==p
    import asyncio
    async def stream():
        return b''.join([part async for part in export_experiment(eid).body_iterator])
    with zipfile.ZipFile(BytesIO(asyncio.run(stream()))) as f:
        assert json.loads(f.read("exhibition.json"))==session.history(eid)
        assert p["lock_hash"] in f.read("exhibition.csv").decode()
        assert len([k for k in f.namelist() if k.endswith("raw.csv")])==3
    storage.init()
    assert session.history(eid)[-2]["record"]==p


def test_contact_changed_and_duplicate(profile):
    eid=experiment()
    tr=sim.generate(sim.Scenario())[0][0]
    for i in range(4):
        tid=capture(eid,tr,str(i))
        if i==3:
            folder=Path(storage.get_trial(tid)["folder"])
            (folder/"raw.csv").write_bytes(b"broken")
        row=api.review(eid,session.Review(trial=tid,free_release=i!=0))
        assert bool(row["reviews"][-1]["reasons"])==(i!=1)
        assert not row["prediction"]


def test_100_demo_reconnects(profile,monkeypatch):
    from app import device
    monkeypatch.setattr(device,"open_port",lambda *a:pytest.fail("real port requested"))
    dev=device.DeviceManager()
    refs=[]
    try:
        for i in range(100):
            assert dev.connect("DEMO")["connected"]
            refs.append(weakref.ref(dev.link))
            dev.owner.submit(dev.link.reference,"EQ").result(timeout=3)
            dev.owner.submit(dev.link.reference,"STRETCH").result(timeout=3)
            dev.owner.submit(dev.link.arm).result(timeout=3)
            assert dev.link.mode=="RECORDING"
            assert not dev.disconnect()["connected"] and not dev.busy
        gc.collect()
        assert not any(r() for r in refs)
        assert len(dev.owner._threads)<=1
    finally:
        dev.owner.shutdown()
        dev.analysis.shutdown()


@pytest.mark.parametrize("zeta",[.1,.5,.9,.99,1,1.01,1.1,2,5])
def test_real_poles(zeta):
    t=np.arange(0,5,.01)
    beta=zeta*8
    expected=sim.displacement(t,8,zeta/4,-.3)
    a,b=damping.basis(t,beta,8)
    np.testing.assert_allclose(a-.3*b,expected,atol=1e-10)
    np.testing.assert_allclose(sim.integrate(t,8,zeta/4,v0=-.3,step=.005),expected,atol=3e-7)


@pytest.mark.parametrize("fault",["sticking","lateral","drift","clip","dropout","ramp","forced mimic","double pull"])
def test_scope(fault):
    result=sim.run(sim.Scenario(fault=fault))["prediction"]
    assert result["research_cP"] is None and not result["approved"]


def test_protocols():
    for mode,count in [("8",144),("15",270),("17",630)]:
        p,_=sim.fast(sim.Scenario(mode=mode,cp=1,rho=1000))
        assert not p["approved"] and p["control_releases"]==count
        assert p["query_releases"]==(54 if mode=="17" else 18)
    assert sim.alignment()["rigs"]==306
    assert 630==sum(int(a["adaptive_releases"]) for a in __import__("csv").DictReader(
        (frozen.ASSETS/"reference_design.csv").read_text().splitlines()))


def test_missing_invalid_and_leakage():
    traces,_,_=sim.generate(sim.Scenario())
    args=dict(acquisition_ok=True,free_release_confirmed=True,same_setup=True,same_sample=True,motion_ok=[True]*3)
    for d in (None,0,np.nan,np.inf,769,1281):
        assert not frozen.predict(traces,d,**args)["research_cP"]
    for key in args:
        assert not frozen.predict(traces,843,**dict(args,**{key:False}))["research_cP"]
    assert not frozen.predict([traces[0]]*3,843,**args)["research_cP"]
    for rho in (770,843,1280):
        r=frozen.predict(traces,rho,**args)
        assert r["research_cSt"]==pytest.approx(r["research_cP"]*1000/rho)
    with pytest.raises(TypeError):
        frozen.predict(traces,843,label="Water",**args)
    assert 63000/843==pytest.approx(74.733096)
    assert 700000/851==pytest.approx(822.561692)
    for k in [0,1,2,3]:
        bad=list(traces[0])
        bad[k]=[np.nan] if k!=3 else None
        assert not frozen.predict([bad,*traces[1:]],843,**args)["research_cP"]


def test_no_overlap():
    rows=[dict(batch=str(i),session=str(i),members=[str(i)],revision=i%2,fluid=i%3,
               cp=10+i,prediction=10+i,u=.01) for i in range(10)]
    assert not controls.evaluate(rows)["eligible"]
    assert controls.evaluate(rows+rows)["reason"]=="Overlapping evidence."
    assert not controls.evaluate(rows[:2])["eligible"]


def test_version_and_rollback(profile):
    eid=experiment()
    exp=storage.get_experiment(eid)
    key=controls.scope(exp)
    rows=[dict(batch=str(i),session=str(i),members=[str(i)],revision=i%2,fluid=i%3,
               cp=10+i,prediction=(10+i)*.95,u=.01) for i in range(14)]
    candidate=controls.evaluate(rows)
    assert candidate["eligible"]
    with storage.connect() as db:
        controls.registry(db)
        db.execute("INSERT INTO exhibition_versions(setup,version,body,action,created) VALUES(?,?,?,?,?)",
                   (key,"fixture",json.dumps(candidate),"candidate",storage.now()))
    with pytest.raises(ValueError):
        controls.decision(eid,"approve","stale")
    assert controls.decision(eid,"approve","fixture")=="fixture"
    assert storage.get_experiment(eid)["metadata"]["exhibition"]["shadow_version"] is None
    second=experiment()
    assert storage.get_experiment(second)["metadata"]["exhibition"]["shadow_version"]=="fixture"
    assert controls.decision(eid,"rollback","fixture")==frozen.SNAPSHOT
    assert storage.get_experiment(second)["metadata"]["exhibition"]["shadow_version"]=="fixture"
    with storage.connect() as db:
        assert controls.latest(db,key,"active")["version"]==frozen.SNAPSHOT


def test_exhibition_stroke_and_trial_budget(profile):
    exp=storage.get_experiment(experiment())
    for mm in (0,3,300,float("nan")):
        with pytest.raises(ValueError):
            session.preflight(exp,mm)
    session.preflight(exp,30)
    exp["metadata"]["exhibition"]["setup_hash"]="wrong"
    with pytest.raises(ValueError):
        session.preflight(exp,30)


def test_asset_failure_closed(tmp_path,monkeypatch):
    traces,_,_=sim.generate(sim.Scenario())
    with monkeypatch.context() as m:
        m.setattr(frozen,"ASSETS",tmp_path)
        frozen.parameters.cache_clear()
        assert frozen.predict(traces,843,motion_ok=[True]*3,acquisition_ok=True,same_setup=True,
                              same_sample=True,free_release_confirmed=True)["research_cP"] is None
    frozen.parameters.cache_clear()
    assert frozen.parameters()[0]
