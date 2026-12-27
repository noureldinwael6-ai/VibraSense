"""Historical arithmetic only. No entry point into the physical registry."""
import numpy as np
from .frozen import predict


def decode(item):
    raw = np.asarray(item["raw"], float)
    if raw.ndim != 2 or raw.shape[1] != 6 or not np.isfinite(raw).all():
        raise ValueError("Invalid device rows")
    return raw[:,0]/1e6, raw[:,1:4], raw[:,4], item["marker_s"]


def replay(data):
    if (data.get("schema") != "vibrasense-parity-1" or data.get("source") != "historical_replay_only"
            or data["columns"] != ["t_us","bx","by","bz","fresh_valid","qmc_status"]
            or len(data["cases"]) != 20 or len(data["traces"]) != 32):
        raise ValueError("Use the original historical export")
    traces = {k:decode(t) for k,t in data["traces"].items()}
    for case_id, case in data["cases"].items():
        selected = [traces[k] for k in case["traces"]]
        yield case_id, predict(selected, case["density_kg_m3"], motion_ok=[True]*len(selected),
                               same_sample=True, same_setup=True, acquisition_ok=True, free_release_confirmed=True)


def parity(data):
    keys = "research_cP research_cSt low_cP high_cP mode reason approved measured_cP measured_cSt".split()
    return {key:{k:record[k] for k in keys} for key,record in replay(data)}
