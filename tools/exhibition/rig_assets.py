"""Extract observable setup statistics and virtual condition specifications only.
All model artifacts remain in the operator's local private resource directory.
"""
import csv
import hashlib
import json
from pathlib import Path
import sys


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as src:
        return list(csv.DictReader(src))


def render(research):
    rig=research/"rig31/results"
    records=rows(rig/"fidelity.csv")
    keys=[tag+"_"+key for tag in "COM" for key in ("swing","early","base_w","base_decay","lin_tau")]
    def vector(r):
        return [float(r[k]) if r[k] else None for k in keys]
    target=next(vector(r) for r in records if r["set"]=="real")
    rigs={r["rig"]:vector(r) for r in records if r["set"]=="earlier"}
    allowed={r["id"] for r in rows(research/"study38/attempts.csv") if r["usable"]=="True"}
    measured=[[r["id"][0],*[float(r[k]) for k in ("w","loss","amp","err","side","dt_std_ms")]]
              for r in rows(rig/"fits.csv") if r["id"] in allowed and r["id"][0] in "COM"]
    catalog=[dict(id=int(r["condition"]),fluid=r["fluid"],temp=float(r["temp_C"]),
                  cp=float(r["ref_cP"]),rho=float(r["rho_kg_m3"]),source=r["source"],density_source=r["density_source"])
             for r in rows(research/"joint33/historical/condition_history.csv")]
    if len(rigs)!=306 or len(catalog)!=198 or not measured:
        raise ValueError("Incomplete parameter set")
    body=dict(conditions=catalog,target=target,rigs=rigs,measured=measured,features=keys)
    return json.dumps(body,sort_keys=True,allow_nan=False,separators=(",",":")).encode()


def install(root,research):
    raw=render(research)
    pin=(root/"app/exhibition/rig-study.sha256").read_text().strip()
    if hashlib.sha256(raw).hexdigest()!=pin:
        raise ValueError("Unexpected rig and property revision")
    (root/"reference_data/exhibition/rig-study.json").write_bytes(raw)


if __name__=="__main__":
    install(Path(__file__).resolve().parents[2]/"studio",Path(sys.argv[1])/"research/VibraSense_Inverse")
