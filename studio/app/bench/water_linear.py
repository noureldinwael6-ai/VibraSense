"""Experimental water-only estimator. Only consume quality-screened, method-matched magnetic features.
The linear estimator is provisional. A computed number does not certify a physical measurement.
No reference identities, fluid labels or temperature lookups are used to predict an unknown.
"""
from dataclasses import dataclass
from math import isfinite
from statistics import median

METHOD = "water-linear-air-corrected/v1"
FIT_ID = "xyz-damped-three-harmonics-drift-v1/5-17s"
STATUS = "experimental_water_only"


def number(value, field):
    if isinstance(value, (bool, str, bytes)) or value is None:
        raise ValueError(f"Invalid {field}")
    x = float(value)
    if not isfinite(x):
        raise ValueError(f"Nonfinite {field}")
    return x


def positive(value, field):
    x = number(value, field)
    if x <= 0:
        raise ValueError(f"Expected positive {field}")
    return x


def reference_water_cp(temp_c):
    """IAPWS SR6-08(2011) section 3, Eq. 7, liquid water at 0.1 MPa.
    For reference preparation and scoring only. Never infer the unknown from temperature.
    """
    t = number(temp_c, "reference temperature") + 273.15
    if not 253.15 <= t <= 383.15:
        raise ValueError("Outside IAPWS SR6-08 equation range")
    u = t / 300
    return (280.68*u**-1.9 + 511.45*u**-7.7 + 61.131*u**-19.6 + 0.45903*u**-40)/1000


@dataclass(frozen=True)
class Reference:
    source: str  # immutable recording key, deduplicated upstream by raw evidence hash
    decay_s_inv: float
    water_cp: float


@dataclass(frozen=True)
class Calibration:
    air_s_inv: float
    gain_cp_s: float
    reference_ids: tuple[str, ...]
    fit_id: str
    setup_key: str
    minimum_net_s_inv: float


def net(decay, air, resolution):
    value = number(decay, "decay") - air
    if not isfinite(value) or value <= resolution:
        raise ValueError("Decay above air background is unresolved")
    return value


def calibrate(air, references, *, setup_key, fit_id, minimum_net_s_inv):
    """For a single water standard. Supply ONLY the selected training releases."""
    air = number(air, "air decay")
    floor = number(minimum_net_s_inv, "resolution")
    if air < 0 or floor < 0 or not fit_id or not setup_key:
        raise ValueError("Invalid setup, method, background or resolution")
    ids, gains = [], []
    for ref in references:
        if not ref.source or ref.source in ids:
            raise ValueError("Missing or duplicate release")
        ids.append(ref.source)
        gains.append(positive(ref.water_cp, "reference cP") / net(ref.decay_s_inv, air, floor))
    if not gains:
        raise ValueError("No reference releases")
    return Calibration(air, positive(median(gains), "gain"), tuple(ids), fit_id, setup_key, floor)


def predict(model, decay_s_inv, *, source, setup_key, fit_id, usable, density_kg_m3=None):
    """Caller verifies signal quality, setup compatibility and provenance before requesting a result."""
    if usable is not True:
        raise ValueError("Unusable or unconfirmed signal")
    if not source or source in model.reference_ids:
        raise ValueError("Missing or in-sample release")
    if setup_key != model.setup_key or fit_id != model.fit_id:
        raise ValueError("Setup or extraction method mismatch")
    floor = number(model.minimum_net_s_inv, "resolution")
    air = number(model.air_s_inv, "air decay")
    if floor < 0 or air < 0:
        raise ValueError("Invalid resolution or air control")
    d = net(decay_s_inv, air, floor)
    cp = positive(d * positive(model.gain_cp_s, "gain"), "dynamic cP")
    cst = None if density_kg_m3 is None else positive(1000*cp/positive(density_kg_m3, "density"), "cSt")
    return {"method": METHOD, "status": STATUS, "dynamic_cp": cp, "kinematic_cst": cst,
            "warning": "One liquid standard. Accuracy for other fluids is unknown."}
