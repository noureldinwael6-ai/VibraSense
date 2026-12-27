"""Independent archived cross-checks for the virtual device. Supply the kit study38 directory."""
import csv
import gzip
import sys
from pathlib import Path

import numpy as np

from app.exhibition import frozen, simulation, studies


def entries(directory, table):
    with gzip.open(directory / (("" if table.startswith("test_") else "reserve_") + table + ".csv.gz"), "rt") as f:
        return {(int(float(r["panel"])),int(float(r["trial"]))):r for r in csv.DictReader(f)}


def verify(directory):
    truth, ref = entries(directory, "y"), entries(directory, "x")
    for family, seed in [("curve",35300),("memory",35800),("grid",36900),("transport",33000),("transport",33001)]:
        losses=[]
        for info,x,rest in studies.trials(simulation.Scenario(seed=seed,design=family),lambda:None):
            key=seed,info["trial"]
            row=truth[key]
            for field in ("density","target","true_rho"):
                np.testing.assert_allclose(info[field],float(row[field]),rtol=1e-10)
            f,reason=frozen.extract(x,rest)
            if not f:
                assert not ref[key]["loss"] and not ref[key]["ret"],(key,reason)
                continue
            key_loss="loss" if "loss" in f else "ret"
            loss=float(ref[key][key_loss])
            losses.append(abs(f[key_loss]/loss-1))
        print(family,seed,len(losses),max(losses),flush=True)
        assert max(losses)<1e-5


def extended(directory,private_folder):
    from app import storage
    storage.HOME=private_folder
    ref=entries(directory,"test_x")
    for seed in [2040000,2040001,2040002,2040003,2040004,2040005,9906,11010]:
        design="templates" if seed>=2040000 else "catalog" if seed==9906 else "outside"
        errors=[]
        for info,x,rest in studies.trials(simulation.Scenario(seed=seed,design=design),lambda:None):
            row=ref[seed,info["trial"]]
            np.testing.assert_allclose(info["density"],float(row["density"]),rtol=1e-10)
            f,reason=frozen.extract(x,rest)
            if f:
                key="loss" if "loss" in f else "ret"
                errors.append(abs(f[key]/float(row[key])-1))
        print(design,seed,len(errors),max(errors),flush=True)
        assert max(errors)<1e-5


if __name__=="__main__":
    verify(Path(sys.argv[1]))
    if len(sys.argv)>2:
        extended(Path(sys.argv[1]),Path(sys.argv[2]))
