"""Conditional sensitivity of the frozen inverse. Never a calibration or coverage claim."""
from pydantic import BaseModel, ConfigDict, Field
import numpy as np
from . import frozen
from .jobs import checkpoint


class Budget(BaseModel):
    model_config = ConfigDict(extra='forbid',allow_inf_nan=False)
    seed:int=Field(default=39,ge=0,le=2**31)
    draws:int=Field(default=64,ge=16,le=256)
    density:float=Field(default=0,ge=0,le=100)
    dry_us:float=Field(default=0,ge=0,le=500)
    setup_pct:float=Field(default=0,ge=0,le=50)
    repeat_pct:float=Field(default=0,ge=0,le=50)
    scale_pct:float=Field(default=0,ge=0,le=50)
    reference_pct:float=Field(default=0,ge=0,le=50)
    temperature:float=Field(default=0,ge=0,le=15)
    rho_per_c:float=Field(default=0,ge=-15,le=15)
    cp_pct_per_c:float=Field(default=0,ge=-30,le=30)


def sensitivity(result,rho,b):
    if not result.get("research_cP") or not result.get("diagnostics"):
        raise ValueError("A resolved waveform estimate is required for sensitivity analysis.")
    # Each shared offset enters once per group. The two thermal sensitivities
    # use the same draw. Percentages are SDs on the natural-log scale.
    fits=[p["diagnostics"] for p in result.get("groups") or [result]]
    spread=[]
    rng=np.random.default_rng(b.seed)
    for d,t,setup,repeat,scale,dry,ref in rng.standard_normal((b.draws,7)):
        checkpoint()
        dt=t*b.temperature
        density=rho+d*b.density+dt*b.rho_per_c
        if not 770<=density<=1280:
            continue
        factor=np.exp(.01*(ref*b.reference_pct+dt*b.cp_pct_per_c))
        values=[]
        for features in fits:
            key="loss" if "loss" in features else "ret"
            loss=features[key]*np.exp(.01*(setup*b.setup_pct+repeat*b.repeat_pct+scale*b.scale_pct))-dry*b.dry_us*1e-6
            if loss<=frozen.DRY:
                break
            prediction=frozen.inverse({**features,key:loss},density)
            if prediction["low_cP"]*factor<.3 or prediction["high_cP"]*factor>1e4:
                break
            values.append(prediction["research_cP"]*factor)
        else:
            cp=float(np.median(values))
            spread.append([cp,cp*1000/density])
    return dict(inputs=b.model_dump(),used=len(spread),withheld=b.draws-len(spread),columns=["cP","cSt"],
                percentiles=[5,50,95],values=np.percentile(spread,[5,50,95],axis=0).tolist() if spread else None,
                scope="Scenario sensitivity only. Conditional on the fit and surviving draws. Zero means omitted. No model residual, unmodelled bias or coverage guarantee.")
