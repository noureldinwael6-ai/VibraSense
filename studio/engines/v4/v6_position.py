"""Host port of VStable::solve. CAL/SIDES are the original v6 model constants.
Only the seven measured offsets from the hash-checked CSV define the usable interval.
"""
from bisect import bisect_right
from math import hypot
from .v6_constants import CENTER, GX70, GY70


def mix(a,b,t):
    return tuple(x+(y-x)*t for x,y in zip(a,b))


def slope(i):
    rates=[(b[2]-a[2])/5 for a,b in zip(CENTER,CENTER[1:])]
    if i in (0,len(CENTER)-1):
        a,b=rates[:2] if i==0 else rates[-2:][::-1]
        return min(3*a,max(0,(3*a-b)/2))
    a,b=rates[i-1:i+1]
    return 2*a*b/(a+b) if min(a,b)>0 else 0


SLOPES=tuple(slope(i) for i in range(len(CENTER)))


def baseline(z):
    i=max(0,min(len(CENTER)-2,int((z-45)//5)))
    t=(z-45-5*i)/5
    a,b=CENTER[i:i+2]
    x,y,_=mix(a,b,t)
    bz=((2*t**3-3*t*t+1)*a[2]+(t**3-2*t*t+t)*5*SLOPES[i]
        +(-2*t**3+3*t*t)*b[2]+(t**3-t*t)*5*SLOPES[i+1])
    return x,y,bz


class ArchiveModel:
    def __init__(self,rows):
        self.zs=[float(r["z_mm"]) for r in rows]
        self.offsets=[]
        for z,r in zip(self.zs,rows):
            axes=[float(r[k]) for k in ("bx_raw","by_raw","bz_raw")]
            self.offsets.append(tuple(a-b for a,b in zip(axes,baseline(z))))

    def field(self,z):
        i=max(0,min(len(self.zs)-2,bisect_right(self.zs,z)-1))
        t=max(0,min(1,(z-self.zs[i])/(self.zs[i+1]-self.zs[i])))
        return tuple(a+b for a,b in zip(baseline(z),mix(*self.offsets[i:i+2],t)))

    def invert(self,bz):
        lo,hi=self.zs[0],self.zs[-1]
        if not self.field(lo)[2]<=bz<=self.field(hi)[2]: return None
        for _ in range(20):
            mid=(lo+hi)/2
            if self.field(mid)[2]<bz: lo=mid
            else: hi=mid
        return (lo+hi)/2

    def solve(self,axes):
        x,y,bz=axes
        if max(map(abs,axes))>30000: return None,None,"Outside the historical position model envelope"
        z=self.invert(bz)
        if z is None: return None,None,"Outside calibrated range"
        cx,cy,_=self.field(z)
        f=(70/z)**3
        gx=[v*f for v in GX70]
        gy=[v*f for v in GY70]
        scale2=120**2
        a=1/9+(gx[0]**2+gx[1]**2)/scale2
        d=1/9+(gy[0]**2+gy[1]**2)/scale2
        b=(gx[0]*gy[0]+gx[1]*gy[1])/scale2
        ex,ey=x-cx,y-cy
        u=(gx[0]*ex+gx[1]*ey)/scale2
        v=(gy[0]*ex+gy[1]*ey)/scale2
        det=a*d-b*b
        sx=max(-4,min(4,(u*d-v*b)/det))
        sy=max(-4,min(4,(v*a-u*b)/det))
        residual=hypot(ex-gx[0]*sx-gy[0]*sy,ey-gx[1]*sx-gy[1]*sy)
        if residual>750: return None,residual,"Calibration mismatch (field changed)"
        if residual>200 or max(abs(sx),abs(sy))>1.6: return None,residual,"Off-axis or changed magnetic field"
        support=.42 if z<100 else .22 if z<150 else .08
        corrected=self.invert(bz-support*(gx[2]*sx+gy[2]*sy))
        if corrected is None: return None,residual,"Outside calibrated range"
        z+=max(-3,min(3,corrected-z))
        if (self.field(z+1)[2]-self.field(z-1)[2])/2<22: return None,residual,"Low sensitivity"
        return z,residual,"Tracking · v6 seven-anchor profile"

