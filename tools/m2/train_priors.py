"""Small offline synthetic benchmark. No capture, holdout label or measured data enters training."""
import csv
import io
import json
import hashlib
from pathlib import Path
import zipfile
import numpy as np
from scipy.linalg import cho_solve,cho_factor
from scipy.spatial.distance import cdist
from engines.mathlab import banks, surrogate

BASE=Path(__file__).resolve().parents[2]


def train():
    bank=banks.load()
    rng=np.random.default_rng(413)
    indices=np.concatenate([np.column_stack([np.full(72,i),rng.integers(6,size=72),
                    rng.integers(7,size=72),rng.integers(81,size=72)]) for i in range(18)])
    p,r,a,m=indices.T
    split=p<15
    mu,rho,A=bank['mu'][m],bank['rho'][r],bank['amp'][a]
    y=bank['magnetic'][p,r,a,m].astype(float)+rng.normal(0,.002,(len(p),161))
    x=surrogate.design(y,rho,A)
    avg=x[split].mean(0)
    scale=np.maximum(x[split].std(0),1e-8)
    z=np.clip((x[split]-avg)/scale,-8,8)
    target=np.log(mu[split])
    offset=target.mean()
    ell=2.5**2*z.shape[1]/6
    K=np.exp(-cdist(z,z,'sqeuclidean')/(2*ell))+.09*np.eye(len(z))
    alpha=cho_solve(cho_factor(K),target-offset)
    # A lightweight tanh network. The auxiliary loss matches reduced sphere drag
    # evaluated at one simulated RMS speed, with no latent speed used for inference.
    with zipfile.ZipFile(BASE.parent/'Data and sheets'/banks.ORIGINS['data/wave_bank.npz']['archive']) as f:
        src=f.read('VibraSense_MathLab/data/selected_profiles.csv')
    known=json.loads((BASE/'evidence/m0/research_assets.json').read_bytes())
    assert any(t['sha256']==hashlib.sha256(src).hexdigest() for t in known[banks.ORIGINS['data/wave_bank.npz']['archive']])
    profiles=list(csv.DictReader(io.StringIO(src.decode())))
    assert np.array_equal([int(i['profile_id']) for i in profiles],bank['profiles'])
    radius=np.array([float(profiles[i]['radius_m']) for i in p[split]])
    u=bank['displacement'][tuple(indices[split].T)]
    speed=np.sqrt(np.mean(np.gradient(u,.05,axis=1)**2,axis=1))*A[split]/1000
    scale_re=2*radius*speed*rho[split]*1000
    def drag(l):
        re=scale_re*np.exp(-l)
        correction=.15*re**.687
        val=np.where(re<=1000,1+correction,.44*re/24)
        grad=np.where(re<=1000,1-.687*correction/(1+correction),0)
        return l+np.log(val),grad
    reference,_=drag(target)
    params=[rng.normal(0,.1,(z.shape[1],32)),np.zeros(32),rng.normal(0,.1,32)]
    first=[np.zeros_like(t) for t in params]
    second=[np.zeros_like(t) for t in params]
    for epoch in range(350):
        W,bias,head=params
        h=np.tanh(z@W+bias)
        pred=h@head+offset
        value,grad=drag(pred)
        g=(pred-target+.2*(value-reference)*grad)/len(z)
        delta=(1-h*h)*head*g[:,None]
        for j,d in enumerate((z.T@delta,delta.sum(0),h.T@g)):
            first[j]=.9*first[j]+.1*d
            second[j]=.999*second[j]+.001*d*d
            params[j]-=.003*first[j]/(np.sqrt(second[j])+1e-8)
    w=dict(mean=avg,scale=scale,train=z,target=target,length2=ell,alpha=alpha,offset=offset,
           W=params[0],bias=params[1],head=params[2])
    scores=surrogate.predict(x[~split],w)
    errors=np.abs(scores/mu[~split,None]-1)*100
    assert np.isfinite(errors).all()
    np.savez_compressed(banks.ROOT/'synthetic_priors.npz',**w)
    audit=dict(seed=413,train=len(z),test=len(scores),train_profiles=bank['profiles'][:15].tolist(),
               test_profiles=bank['profiles'][15:].tolist(),methods=['kNN','GP','drag_regularized_MLP'],
               median_pct=np.median(errors,axis=0).tolist(),p90_pct=np.percentile(errors,90,axis=0).tolist(),
               kind='held-out synthetic bank profiles, diagnostic only',production_weight=0)
    print(json.dumps(audit,indent=2))


if __name__=='__main__':
    train()
