"""Matched blind-emboss dies. Independent of ink-bearing relief geometry."""
from dataclasses import dataclass, replace, asdict
import math
import numpy as np
from scipy.ndimage import distance_transform_edt
from engine import Settings, load_art

@dataclass
class EmbossSettings:
    width: float = 30.
    margin: float = 3.
    step: float = .025
    threshold: float = .5
    depth: float = .4
    paper: float = .25
    allowance: float = .03
    compression: float = 100.
    bevel: float = 45.
    rounding: float = .08
    female_base: float = 2.
    male_base: float = 2.
    effect: str = 'emboss'
    mirror: bool = False

    def validate(self):
        for key,value in asdict(self).items():
            if key not in ('effect','mirror') and (not isinstance(value,(int,float)) or not math.isfinite(value)):
                raise ValueError('Nieprawidłowy parametr: '+key)
        if not (0<self.width<=302 and .01<=self.step<=.25 and 1<=self.margin<=30 and 0<=self.threshold<=1):
            raise ValueError('Nieprawidłowy rozmiar, margines, krok lub próg.')
        if not (.05<=self.depth<=3 and .03<=self.paper<=2 and 0<=self.allowance<=.5 and 50<=self.compression<=100):
            raise ValueError('Nieprawidłowa głębokość, grubość papieru lub luz.')
        if not (15<=self.bevel<=75 and 0<=self.rounding<=1 and .5<=self.female_base<=20 and .5<=self.male_base<=20):
            raise ValueError('Nieprawidłowy kąt, zaokrąglenie lub podstawa.')
        if self.effect not in ('emboss','deboss') or not isinstance(self.mirror,bool):
            raise ValueError('Nieprawidłowa orientacja.')

    @property
    def gap(self):
        return self.paper*self.compression/100+self.allowance

def cavity_profile(distance,depth,bevel,rounding):
    """Rounded, monotone ramp inside the artwork mouth. Angle from plate plane.
    Rounding is transition length along XY, not a circular tool radius.
    """
    slope=math.tan(math.radians(bevel))
    if rounding==0:
        return np.clip(slope*distance,0,depth)
    def smooth_ramp(v):
        return np.where(v<=0,0,np.where(v<rounding,v*v/(2*rounding),v-rounding/2))
    return np.clip(slope*(smooth_ramp(distance)-smooth_ramp(distance-depth/slope)),0,depth)

def counter_profile(distance,s):
    """Conservative spherical-clearance envelope of the female depth profile.

    For horizontal separation r<=g, any other point has distance to the mouth
    >= distance-r (1-Lipschitz). A male point at height M must satisfy
    M <= D(distance-r)+g-sqrt(g*g-r*r). Use interval bounds rather than just
    sampled r to avoid understating clearance between offset samples.
    """
    g=s.gap
    # Values on a one-dimensional distance lookup, not a giant 3D voxel array.
    delta=min(s.step/8,.005)
    limit=s.depth/math.tan(math.radians(s.bevel))+s.rounding+g+delta
    d=np.arange(math.ceil(limit/delta)+1,dtype=np.float64)*delta
    table=cavity_profile(d,s.depth,s.bevel,s.rounding)
    n=max(32,min(512,math.ceil(g/delta)))
    edges=np.linspace(0,g,n+1)
    for lo,hi in zip(edges[:-1],edges[1:]):
        candidate=cavity_profile(np.maximum(0,d-hi),s.depth,s.bevel,s.rounding)+g-math.sqrt(max(0,g*g-lo*lo))
        np.minimum(table,candidate,out=table)
    # Floor the distance lookup: monotonic profile means this is conservative.
    ix=np.minimum((distance/delta).astype(np.int32),len(d)-1)
    return np.maximum(0,table[ix])

def pair_from_mask(x,y,ink,s):
    s.validate()
    if not ink.any(): raise ValueError('Brak czarnych elementów do tłoczenia.')
    if ink[0].any() or ink[-1].any() or ink[:,0].any() or ink[:,-1].any():
        raise ValueError('Grafika musi mieć wolny margines.')
    dx,dy=x[1]-x[0],y[1]-y[0]
    distance=np.maximum(0,distance_transform_edt(ink,sampling=(dy,dx))-max(dx,dy)/2)
    D=cavity_profile(distance,s.depth,s.bevel,s.rounding)
    M=counter_profile(distance,s)
    # Explicit bound also protects against floating point cancellation.
    M=np.minimum(D,M)
    female=(s.female_base+s.depth-D).astype(np.float32)
    male=(s.male_base+M).astype(np.float32)
    # The upper tool is reflected about X when printed face-up and then
    # flipped face-to-face about the Y axis for assembly.
    if s.effect=='emboss':
        female=female[:,::-1].copy()
    else:
        male=male[:,::-1].copy()
    info=dict(width_mm=float(x[-1]),height_mm=float(y[-1]),
        target_depth_mm=s.depth,actual_depth_mm=float(D.max()),
        counter_height_mm=float(M.max()),paper_mm=s.paper,gap_mm=s.gap,
        backing_gap_mm=s.female_base+s.depth+s.male_base+s.gap,
        female_land_mm=s.female_base+s.depth, male_land_mm=s.male_base,
        minimum_vertical_gap_mm=float((s.gap+D-M).min()),
        reduced_fraction=float(np.count_nonzero(ink&(D<s.depth-1e-5))/ink.sum()),
        lost_counter_fraction=float(np.count_nonzero(ink&(M<=1e-6))/ink.sum()),
        effect=s.effect,upper_tool='female' if s.effect=='emboss' else 'male')
    return {'female':female,'male':male,'depth':D,'counter':M,'ink':ink,'info':info}

def generate_pair(data,name,s):
    s.validate()
    art=Settings(width=s.width,margin=s.margin,step=s.step,threshold=s.threshold,
                 mirror=s.mirror,screen='none',adaptive=False)
    x,y,ink=load_art(data,name,art)
    return x,y,pair_from_mask(x,y,ink,s)
