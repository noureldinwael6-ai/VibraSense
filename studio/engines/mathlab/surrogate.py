"""Synthetic priors. Inference only. Contracts match the offline trainer."""
from functools import lru_cache
import numpy as np
from . import methods
from .banks import ROOT

GROUPS=('classical','topology','energy','weak','sparse','fractional','koopman','common')


def design(y,rho,stroke):
    return methods.design_matrix(methods.features(y),rho,stroke,GROUPS)


@lru_cache(maxsize=1)
def weights():
    with np.load(ROOT/'synthetic_priors.npz',allow_pickle=False) as data:
        return dict(data)


def predict(x,w):
    q=np.clip((x-w['mean'])/w['scale'],-8,8)
    d=np.sum((q[:,None,:]-w['train'][None,:,:])**2,axis=-1)
    idx=np.argsort(d,axis=1)[:,:24]
    jitter=np.take_along_axis(d,idx,1)
    a=1/np.sqrt(np.maximum(jitter,1e-12))
    knn=np.sum(w['target'][idx]*a,axis=1)/a.sum(1)
    gp=np.exp(-d/(2*w['length2']))@w['alpha']+w['offset']
    nn=np.tanh(q@w['W']+w['bias'])@w['head']+w['offset']
    return np.exp(np.stack([knn,gp,nn],axis=1))
