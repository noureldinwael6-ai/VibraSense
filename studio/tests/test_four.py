"""Offline direct-workflow checks. The temporary physical fixtures are entirely generated."""
import asyncio
import json
import math
import zipfile
from io import BytesIO
import pytest
from app import storage
from app.exhibition import api, controls, direct, session, simulation as sim
from test_exhibition import capture, profile


def start(**changes):
    values=dict(mode='sample',name='QA fixture',operator='Analyst',apparatus='prototype-1',
                setup_revision='Rig A',density=843,uncertainty=2,density_source='QA',
                temperature_uncertainty_c=.5,releases=3,setup_checked=True,matching_rig=True)
    return direct.Setup(**dict(values,**changes))


def state(**changes):
    return dict(dict(connection_state="connected",sensor_state="ready",connected=True,device=dict(temp=20),status_age_s=.1,
                     identity=dict(capabilities=["RAW1","EVID1","HOLD2","MOTION1"])),**changes)


def test_probe_gate_and_plan(profile):
    for changed in [dict(demo=True),dict(sensor_state="not_ready"),dict(busy=True),dict(status_stale=True),dict(status_age_s=3),
                    dict(can_recover=True),dict(device=dict(temp=85)),dict(device=dict(temp=20,temp_pending=True)),
                    dict(identity={}),dict(device={}),dict(connected=False),dict(status_failures=1)]:
        with pytest.raises(ValueError):
            direct.create(start(),state(**changed))
    assert not storage.list_experiments()
    for n in range(2,13):
        sizes=direct.batches(n)
        assert sum(sizes)==n and set(sizes)<={2,3}
        eid=direct.create(start(releases=n,mode='calibrate',profile='Custom'),state())['id']
        e=storage.get_experiment(eid)
        assert e['target_trials']==n and e['temperature']==20
        assert e['metadata']['exhibition']['group_size']==n and e['metadata']['studio']['mode']=='calibrate'
        session.preflight(e,30)
        with pytest.raises(ValueError):
            session.preflight(e,20)
    assert len(api.records()['records'])==11
    for n in [1,13,2.1,True]:
        with pytest.raises(ValueError):
            start(releases=n)


def test_anchor_units_and_limits():
    for ref in direct.anchors():
        p=dict(mode='oscillation',density_kg_m3=ref['density_kg_m3'],temperature_c=20,
               research_cP=7.,loss_s=ref['loss_s'],diagnostics=dict(w=13.,nfit=2))
        d=direct.compare(p)
        assert d['nearest']['name']==ref['name'] and not d['approved']
        assert d['estimate']['cp']==pytest.approx(ref['cp'])
        assert d['estimate']['cst']==pytest.approx(1000*ref['cp']/p['density_kg_m3'])
        assert d['ratio']==pytest.approx(d['beta_per_s']/13.)
        assert not direct.compare(p,matching=False)['nearest']
        for updates in [dict(temperature_c=40),dict(mode='monotone'),dict(research_cP=None),
                        dict(loss_s=math.nan),dict(loss_s=30.),dict(diagnostics=dict(nfit=1))]:
            assert not direct.compare(dict(p,**updates))['nearest']


def fixture_session(n=3,mode='sample'):
    eid=direct.create(start(releases=n,mode=mode,profile='Custom'),state())['id']
    traces=[tr for k in range((n+2)//3) for tr in sim.generate(sim.Scenario(),replicate=k)[0]]
    for i,tr in enumerate(traces[:n]):
        tid=capture(eid,tr,str(i))
        result=api.review(eid,session.Review(trial=tid,trial_name=f'QA {i+1}',free_release=True))
        assert not result['reviews'][-1]['reasons']
    return result


def test_visible_workflow(profile,monkeypatch):
    from app.server import export_experiment
    monkeypatch.setenv('VIBRASENSE_OFFLINE','1')
    result=fixture_session(mode='calibrate')
    eid=result['experiment']['id']
    p=result['prediction']
    assert p['research_cP'] and not p['measured_cP'] and not p['direct']['approved']
    assert len(p['model_rows'])>1
    assert {v['bank'] for v in p['virtual_banks']}=={'MathLab','Twin'}
    assert all(v['low']<=v['cp']<=v['high'] for v in p['virtual_banks'])
    assert len(p['direct']['points'])==3
    assert session.digest({k:v for k,v in p.items() if k!='lock_hash'})==p['lock_hash']
    json.dumps(result,allow_nan=False)
    history=api.records()['records'][0]
    assert history['calibration'] and [t['name'] for t in history['trials']]==['QA 1','QA 2','QA 3']
    assert api.trace(history['trials'][0]['id'])['chart']['fit']
    reply=asyncio.run(api.explain(eid))
    assert 'estimate_viscosity' in reply['cards']
    ref=controls.Reference(source_class='estimated',source='QA estimate',custody='fixture',operator='QA',
                           cp=63,uncertainty_cp=10,temperature_c=20,independent=False,certified=False)
    assert not controls.attach(eid,ref)['candidate_only']
    assert not direct.learned(result['experiment'],'fixture',p)
    assert api.status(eid)['prediction']==p

    async def stream():
        return b''.join([part async for part in export_experiment(eid).body_iterator])
    with zipfile.ZipFile(BytesIO(asyncio.run(stream()))) as z:
        assert b'QA 1' in z.read('direct_releases.csv')
        assert b'Study 38' in z.read('direct_models.csv')
        assert sum(k.endswith('raw.csv') for k in z.namelist())==3
        assert p['lock_hash'] in z.read('exhibition.json').decode()


def test_five_releases_and_sensitivity(profile):
    result=fixture_session(n=5)
    p=result['prediction']
    assert p['research_cP'] and p['direct']['nearest']
    assert [v['release_numbers'] for v in p['groups']]==[[1,2,3],[4,5]]
    assert len(set(p['contents']))==5
    sim_result=sim.sensitivity(p,p['density_kg_m3'],sim.Budget(draws=16))
    assert sim_result['used']==16 and sim_result['values'][1][0]==pytest.approx(p['research_cP'])


def test_only_earlier_intact_certified_controls_can_teach(profile):
    from pathlib import Path
    from app.m5 import runtime
    result=fixture_session(mode='calibrate')
    eid=result['experiment']['id']
    control=controls.Reference(source_class='measured',source='TEST FIXTURE',custody='QA',operator='QA',
                  cp=61,uncertainty_cp=1,temperature_c=20,independent=True,certified=True)
    entry=controls.attach(eid,control)
    assert entry['candidate_only']
    scope=entry['instrument']
    query=storage.get_experiment(direct.create(start(name='Other sample'),state())['id'])
    assert not direct.learned(query,scope,result['prediction'])
    prediction=dict(temperature_c=20,contents=['new'])
    assert not direct.learned(query,'other instrument',prediction)
    points=direct.learned(query,scope,prediction)
    assert len(points)==1 and points[0]['cp']==61
    assert direct.compare(result['prediction'],matching=False,extra=points)['nearest']['cp']==61
    tools=api.Explanation(result)
    body=runtime.request_body(tools,tools.ident,'')
    assert 'compare_estimators' in str(body)
    t=storage.get_trial(result['attempts'][0]['id'])
    (Path(t['folder'])/'raw.csv').write_text('altered fixture')
    assert not direct.learned(query,scope,prediction)


def automatic_setup(mode="sample",apparatus="measured-60g"):
    return direct.Setup(mode=mode,name="QA fixture",apparatus=apparatus,
                        profile="Custom",density=843,uncertainty=2,releases=3,setup_checked=True)


def test_simplified_setup_uses_sensor_only(profile):
    from pydantic import ValidationError
    plan=automatic_setup()
    with pytest.raises(ValidationError):
        direct.Setup(**plan.model_dump(),temperature_c=20)
    for bad in [dict(raw={"state":"STOPPED"}),dict(raw={"state":"LIVE"}),
                dict(device={"temp":float("nan")}),dict(status_age_s=2.01),
                dict(device={"temp":85}),dict(device={"temp":19,"temp_pending":True})]:
        with pytest.raises(ValueError):
            direct.create(plan,state(**bad))
    assert not storage.list_experiments()
    e=storage.get_experiment(direct.create(plan,state(device={"temp":19.875}))["id"])
    saved=e["metadata"]["exhibition"]
    assert e["temperature"]==saved["temperature_c"]==19.875
    assert saved["density_source"]=="independent entry" and saved["operator"]=="Not recorded"
    assert saved["setup_revision"]=="auto-"+saved["setup_hash"]
    assert saved["temperature_uncertainty_c"] is None and session.temperature_window(saved)==.5
    assert e["metadata"]["temperature_origin"]=="live probe"
    assert e["metadata"]["studio"]["reference_policy"]=="automatic"
    assert saved["profile"]=="Blind sample"


@pytest.mark.parametrize("mode,rig,compatible",[
    ("sample","measured-60g",True),("calibrate","measured-60g",True),("sample","prototype-1",False)])
def test_automatic_real_and_virtual_comparison(profile,mode,rig,compatible):
    eid=direct.create(automatic_setup(mode,rig),state(device={"temp":19.75}))["id"]
    for i,tr in enumerate(sim.generate(sim.Scenario())[0]):
        tid=capture(eid,tr,str(i))
        info=api.review(eid,session.Review(trial=tid,free_release=True))
        assert not info["reviews"][-1]["reasons"]
    p=info["prediction"]
    d=p["direct"]
    assert p["temperature_c"]==20 and d["selection"]=="automatic"
    assert p["model_guidance"]==api.Explanation(info).tools["compare_estimators"]["text"]
    assert d["reference_setup_compatible"] is compatible
    assert p["research_cP"] and p["measured_cP"] is None and not d["approved"]
    assert {v["bank"] for v in p["virtual_banks"]}=={"MathLab","Twin"}
    if compatible:
        assert len(d["points"])==3 and d["nearest"] and d["estimate"]
        assert d["estimate"]["cst"]==pytest.approx(1000*d["estimate"]["cp"]/843)
        facts=api.Explanation(info).tools["estimate_viscosity"]["facts"]
        assert [v["value"] for v in facts]==[d["estimate"]["cp"],d["estimate"]["cst"],
                                             p["research_cP"],p["research_cSt"]]
    else:
        assert not d["points"] and d["nearest"] is d["estimate"] is None
    ref=controls.ProbeReference(source_class="estimated",cp=63,uncertainty_cp=10,
        source="fixture",custody="test lot",independent=False,certified=False,
        temperature_basis="recorded probe")
    if mode=="calibrate":
        saved=controls.attach(eid,ref)
        assert saved["temperature_c"]==20 and saved["temperature_basis"]=="recorded probe"
        assert not saved["candidate_only"] and saved["operator"]=="Not recorded"
        assert api.status(eid)["prediction"]==p
    else:
        with pytest.raises(ValueError):
            controls.attach(eid,ref)


def test_no_temperature_substitution_from_setup_or_database(profile):
    eid=direct.create(automatic_setup(),state())["id"]
    tid=capture(eid,sim.generate(sim.Scenario())[0][0],"temperature mismatch")
    with storage.connect() as db:
        db.execute("UPDATE trials SET temperature=20.1 WHERE id=?",(tid,))
    info=api.review(eid,session.Review(trial=tid,free_release=True))
    assert any("recorded probe" in r for r in info["reviews"][0]["reasons"])
    assert not info["prediction"]
