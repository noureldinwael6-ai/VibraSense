"""Prepare a local-only, non-portable Study 38 residual library for the operator."""
import csv
import hashlib
from pathlib import Path
import sys

import numpy as np


def prepare(base,output):
    entries={}
    required="C2 C3 C4 C5 C7 O1 O2 O3 O4 O5 M1 M3 M4 M5 W1 W3 S2 A1 A2 A4 A5".split()
    for fits,noise in [("rig31/results/fits.csv","rig31/results/residuals.npz"),
                       ("review35/result/new_fits.csv","review35/residuals35.npz")]:
        with np.load(base/noise,allow_pickle=False) as data,(base/fits).open() as f:
            for row in csv.DictReader(f):
                k=row["id"]
                if k in required:
                    entries["fit"+k]=[float(row[c]) for c in "loss w h p c j g ux uy uz amp origin0 origin1 origin2".split()]
                    entries[k]=data[k]
    assert len(entries)==2*len(required)
    with output.open('xb') as f:
        np.savez(f,**entries)
    return hashlib.sha256(output.read_bytes()).hexdigest()


if __name__=="__main__":
    print(prepare(Path(sys.argv[1])/"research/VibraSense_Inverse",Path(sys.argv[2])))
