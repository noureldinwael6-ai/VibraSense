"""Window-matched low-viscosity comparison, without instrument access."""
import json
import numpy as np
import pytest

from app.exhibition import axial, direct
from app.exhibition.session import digest


@pytest.mark.parametrize("index,cp,rho,temp",[
    (0,1.0155230382,1000,19.41),(1,63.,843,19.38),(2,700.,851,21.22)])
def test_exact_reference_uses_own_density_and_separate_sample_units(index,cp,rho,temp):
    ref=direct.anchors()[index]
    sample_density=rho-10
    query=dict(mode="oscillation",temperature_c=temp,density_kg_m3=sample_density,
               loss_s=axial.DRY+(ref["loss_s"]-axial.DRY)*sample_density/rho,
               diagnostics=dict(w=8.8,nfit=2),research_cP=99.)
    nearest=direct.compare(query)["nearest"]
    assert nearest["name"]==ref["name"]
    assert nearest["cp"]==pytest.approx(cp)
    assert nearest["cst"]==pytest.approx(cp*1000/rho)
    assert nearest["equivalent_cSt"]==pytest.approx(cp*1000/sample_density)
    assert nearest["temperature_c"]==temp
    assert not direct.compare(dict(query,temperature_c=temp+2.01))["nearest"]


def test_temperature_gap_never_presents_water_for_sunflower_or_ranks_against_it():
    oil=direct.anchors()[1]
    p=dict(mode="oscillation",temperature_c=21.4,density_kg_m3=843,
           loss_s=oil["loss_s"],diagnostics=dict(w=8.8,nfit=2),research_cP=71.)
    assert direct.compare(dict(p,temperature_c=21.38))["nearest"]["cp"]==pytest.approx(63.)
    check=direct.compare(p)
    assert check["nearest"] is None and check["estimate"] is None
    assert "temperature" in check["reason"]
    # An earlier locked decision remains intact, including while recording.
    wrong=dict(check["points"][0],equivalent_cSt=1000*check["points"][0]["cp"]/843)
    old=dict(p,direct=dict(check,nearest=wrong,estimate=dict(cp=60.,cst=60./.843)))
    old["model_rows"]=direct.model_rows(old)
    old["lock_hash"]=digest(old)
    before=json.dumps(old,sort_keys=True)
    view=direct.reassess({},old,[],[],fit_traces=False)
    assert view["original_lock"]==old["lock_hash"]
    assert view["direct"]["nearest"] is None and view["direct"]["estimate"] is None
    assert all("rank" not in row for row in direct.ranked_models(view))
    assert json.dumps(old,sort_keys=True)==before


def trace(beta,phase=0.):
    t=np.arange(-.4,20,.01)
    u=np.maximum(t,0.)
    z=3000*np.exp(-beta*u)*np.cos(2*np.pi*1.39*u+phase)
    # An orthogonal swing has a very different frequency and decay.
    side=2100*np.sin(.81*2*np.pi*u)*np.exp(-.16*u)
    x=np.stack((side, .05*side, z),1).round()
    return t,x,np.ones(len(t)),0.


def test_projection_and_repeatability():
    traces=[trace(.225),trace(.235,.01),trace(.245,.05)]
    a=axial.estimate(traces,19.5,990)
    b=axial.estimate(list(reversed(traces)),21,990)
    assert a["cp"]==pytest.approx(b["cp"])
    assert a["pure_water_reference_cp"]!=b["pure_water_reference_cp"]
    assert a["cst"]==pytest.approx(1000*a["cp"]/990)
    assert a["release_range"][0]<a["cp"]<a["release_range"][1]
    assert a["frequency_range_hz"]==pytest.approx([1.39,1.39],abs=.003)
    assert a["cp"]==a["releases"][1]["cp"]
    assert not a["approved"]
    json.dumps(a,allow_nan=False)


def test_invalid_member_is_not_dropped():
    a,b=trace(.22),trace(.225,.1)
    with pytest.raises(ValueError,match="repeated"):
        axial.estimate([a,a],20,1000)
    with pytest.raises(ValueError):
        axial.estimate([a,b],23,1000)
    with pytest.raises(ValueError):
        axial.estimate([a,b],20,845)
    b[2][280]=0
    with pytest.raises(ValueError,match="invalid"):
        axial.estimate([a,b],20,1000)
    with pytest.raises(ValueError):
        axial.estimate([a,trace(.31)],20,1000)


def test_no_jump_over_temperature_exclusion():
    p=dict(mode="oscillation",temperature_c=21.405,density_kg_m3=1000,
           loss_s=.007,diagnostics=dict(w=8.8,nfit=2),research_cP=1.)
    d=direct.compare(p)
    assert d["nearest"]["name"]=="Water" and not d["estimate"]
    assert "intermediate" in d["reason"]
    assert direct.compare(dict(p,temperature_c=21.37))["estimate"]
    assert not direct._local_candidate(dict(d,reference_setup_compatible=False))
    d.update(reference_setup_compatible=True)
    assert direct._local_candidate(d)
    d["points"].append(dict(certified=True,eligible=True))
    assert not direct._local_candidate(d)


def test_calibration_is_disjoint(monkeypatch):
    a,b=trace(.219),trace(.222,.04)
    member=axial.fit(a)["content"]
    monkeypatch.setattr(axial,'CONTROLS',((member,*axial.CONTROLS[0][1:]),axial.CONTROLS[1]))
    with pytest.raises(ValueError,match="control"):
        axial.estimate([a,b],20,1000)


def test_reference_order_is_by_distance_and_does_not_rewrite_history():
    oil=direct.anchors()[1]
    rho=832
    p=dict(density_kg_m3=rho,direct=dict(nearest=oil,estimate=dict(cp=80.048)),
           research_cP=76.773,expert_raw_cP={"joint_mae":73.668,"lower":45.})
    p["model_rows"]=direct.model_rows(p)
    before=json.dumps(p,sort_keys=True)
    ranked=direct.ranked_models(p)
    assert [r["name"] for r in ranked]==["joint mae","Study 38","Direct interpolation","lower"]
    assert ranked[0]["difference_pct"]==pytest.approx(100*(73.668-63)/63)
    assert ranked[0]["cst"]==pytest.approx(73.668*1000/832)
    assert oil["cst"]==pytest.approx(63*1000/843)
    assert [r["rank"] for r in ranked]==[1,2,3,4]
    assert json.dumps(p,sort_keys=True)==before
    assert all("rank" not in r for r in direct.ranked_models(dict(p,direct={})))
    assert direct.ranked_models(None)==[]
