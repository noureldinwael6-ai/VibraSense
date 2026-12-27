"""Passive spring, nonlinear resistance and two memory states (Study 38).
Position is normalized by the stroke, velocity in strokes/s and loss in seconds.
"""
import numpy as np
from .jobs import checkpoint


def passive(w, tau, memory=0., drag=0., cubic=0., kick=0., steps=2):
    """Independent fixed-step RK4 for the 100 Hz acquisitions in passive.cpp."""
    w2 = w*w
    n = max(steps, int(.01*w2*(tau+memory))+1)
    dt = .01/n
    out = np.empty(1801)
    x, v, a, b = 1., kick, 0., 0.
    out[0] = x

    def accel(z, u, p, q):
        return -w2*(z*(1+cubic*z*z)+tau*u+memory*(.70*(u-p)+.30*(u-q)))-drag*u*abs(u)

    for i in range(1, len(out)):
        if i%128==0:
            checkpoint()
        for _ in range(n):
            x1, v1, a1, b1 = v, accel(x,v,a,b), (v-a)*25., (v-b)/.45
            u, p, q = v+dt*v1/2, a+dt*a1/2, b+dt*b1/2
            x2, v2, a2, b2 = u, accel(x+dt*x1/2,u,p,q), (u-p)*25., (u-q)/.45
            u, p, q = v+dt*v2/2, a+dt*a2/2, b+dt*b2/2
            x3, v3, a3, b3 = u, accel(x+dt*x2/2,u,p,q), (u-p)*25., (u-q)/.45
            u, p, q = v+dt*v3, a+dt*a3, b+dt*b3
            x4, v4, a4, b4 = u, accel(x+dt*x3,u,p,q), (u-p)*25., (u-q)/.45
            x += dt*(x1+2*x2+2*x3+x4)/6
            v += dt*(v1+2*v2+2*v3+v4)/6
            a += dt*(a1+2*a2+2*a3+a4)/6
            b += dt*(b1+2*b2+2*b3+b4)/6
        out[i] = x
    if not np.isfinite(out).all():
        raise ValueError("Unstable rig parameters")
    return out


def mech(w,tau,mem=0,q=0,cub=0,v0=0):
    return passive(float(w),float(tau),float(mem),float(q),float(cub),float(v0))
