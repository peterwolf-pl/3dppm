"""Press calibration targets in physical millimetres, independent of relief Z.

Panel coordinates are readable on the impression (top-left origin).
Only the final assembled mask and its matching floor/relief fields are mirrored.
"""
from functools import lru_cache
import math
import numpy as np
from PIL import Image, ImageDraw, ImageFont

PANEL_W, PANEL_H = 48., 30.
PRINT_MODES = ('print-full', 'print-sans', 'print-serif', 'print-lines', 'print-raster')
PANELS = PRINT_MODES[1:]
WIDTHS = (.02,.04,.06,.08,.10,.15,.20,.30,.40,.80)
DOTS = (.04,.06,.08,.10,.15,.20,.30,.40,.60,.80)
TEXT_SCALE = 100  # samples/mm for antialiased glyph outlines, before geometry sampling


@lru_cache(maxsize=256)
def font(pt, family='sans', bold=False):
    """Use real scalable fonts; never silently substitute a bitmap font."""
    if family == 'serif':
        names = ('DejaVuSerif-Bold.ttf','LiberationSerif-Bold.ttf','Times New Roman Bold.ttf') if bold else ('DejaVuSerif.ttf','LiberationSerif-Regular.ttf','Times New Roman.ttf')
    else:
        names = ('DejaVuSans-Bold.ttf','LiberationSans-Bold.ttf','Arial Bold.ttf') if bold else ('DejaVuSans.ttf','LiberationSans-Regular.ttf','Arial.ttf')
    dirs = ('','/Library/Fonts/','/System/Library/Fonts/Supplemental/','/usr/share/fonts/truetype/dejavu/','/usr/share/fonts/truetype/liberation2/')
    for name in names:
        for directory in dirs:
            try:
                return ImageFont.truetype(directory+name, round(pt*25.4/72*TEXT_SCALE))
            except OSError:
                continue
    raise ValueError('Brak skalowalnych fontów. Zainstaluj DejaVu Sans i DejaVu Serif (Regular/Bold) lub Arial i Times New Roman.')


class Panel:
    def __init__(self,x,y,relief,base):
        self.x=x
        self.t=PANEL_H-y  # physical Y increases upwards; layout Y increases downwards
        self.ink=np.zeros((len(y),len(x)),bool)
        self.local=np.full(self.ink.shape,relief,np.float32)
        self.floor=np.full(self.ink.shape,base,np.float32)
        self.relief,self.base=relief,base
        self.pos=Image.new('L',(4801,3001),0)
        self.neg=Image.new('L',self.pos.size,0)
        self.dp,self.dn=ImageDraw.Draw(self.pos),ImageDraw.Draw(self.neg)

    def text(self,x,t,value,pt=2.8,family='sans',bold=False,reverse=False):
        f=font(pt,family,bold)
        d=self.dn if reverse else self.dp
        l,u,r,b=d.textbbox((0,0),value,font=f)
        d.text((round(x*TEXT_SCALE-(l+r)/2),round(t*TEXT_SCALE-(u+b)/2)),value,font=f,fill=255)

    def region(self,x0,t0,x1,t1):
        a=np.flatnonzero((self.x>=x0-1e-8)&(self.x<=x1+1e-8))
        b=np.flatnonzero((self.t>=t0-1e-8)&(self.t<=t1+1e-8))
        return np.ix_(b,a),self.x[a][None,:],self.t[b][:,None]

    def rect(self,x0,t0,x1,t1,value=True):
        idx,_,_=self.region(x0,t0,x1,t1)
        self.ink[idx]=value

    def segment(self,x0,t0,x1,t1,w,value=True):
        r=w/2
        idx,X,T=self.region(min(x0,x1)-r,min(t0,t1)-r,max(x0,x1)+r,max(t0,t1)+r)
        dx,dt=x1-x0,t1-t0
        q=np.clip(((X-x0)*dx+(T-t0)*dt)/(dx*dx+dt*dt),0,1)
        hit=(X-x0-q*dx)**2+(T-t0-q*dt)**2<=r*r+1e-12
        self.ink[idx]=np.where(hit,value,self.ink[idx])

    def dot(self,x,t,d,value=True):
        r=d/2
        idx,X,T=self.region(x-r,t-r,x+r,t+r)
        hit=(X-x)**2+(T-t)**2<=r*r+1e-12
        self.ink[idx]=np.where(hit,value,self.ink[idx])

    def depth(self,x0,t0,x1,t1,fraction):
        idx,_,_=self.region(x0,t0,x1,t1)
        self.local[idx]=self.relief*fraction
        self.floor[idx]=self.base+self.relief*(1-fraction)

    def finish(self):
        xi=np.clip(np.rint(self.x*TEXT_SCALE).astype(int),0,4800)
        yi=np.clip(np.rint(self.t*TEXT_SCALE).astype(int),0,3000)
        idx=np.ix_(yi,xi)
        self.ink|=np.asarray(self.pos)[idx]>=128
        self.ink&=~(np.asarray(self.neg)[idx]>=128)
        return self.ink,self.local,self.floor


def typography(p,family):
    p.text(24,1.05,('SANS' if family=='sans' else 'SERIF')+' / '+font(5,family).getname()[0],3.2,bold=True)
    for col in range(4):
        bold=col>=2
        left=.35+col*11.85
        p.text(left+5.9,2.4,('BOLD' if bold else 'REG')+('  2-7 pt' if col%2==0 else '  8-13 pt'),2.7,bold=True)
        for row in range(6):
            pt=2+row+6*(col%2)
            t=3.15+row*4.45
            p.text(left+.75,t+2.17,str(pt),2.6)
            p.text(left+4.93,t+2.17,'Ag',pt,family,bold)
            p.rect(left+8.45,t+.08,left+11.75,t+4.27)
            p.text(left+10.10,t+2.17,'e',pt,family,bold,reverse=True)


def lines(p):
    p.text(24,.95,'RULES / REVERSE / DOTS / RELIEF',3.3,bold=True)
    for i,w in enumerate(WIDTHS):
        x=6.4+i*4.32
        p.text(x,2.6,format(w,'.2f'),2.5)
        p.segment(x,3.8,x,6.1,w)
        p.segment(x-1.25,7.1,x+1.25,7.1,w)
        p.segment(x-.9,9.5,x+.9,11.3,w)
        p.rect(x-1.65,12.1,x+1.65,15.2)
        p.segment(x,12.65,x,14.65,w,False)
        p.segment(x-.9,13.65,x+.9,13.65,w,False)
        p.dot(x,17.1,DOTS[i])
        p.rect(x-1.45,18.05,x+1.45,20.05)
        p.dot(x,19.05,DOTS[i],False)
        p.text(x,21,format(DOTS[i],'.2f'),2.5)
    for t,lab in ((5,'V'),(7.1,'H'),(10.3,'45'),(13.65,'REV'),(17.1,'DOT'),(19.05,'HOLE')):
        p.text(2.4,t,lab,2.5,bold=True)
    # Identical artwork at four depths; same plane, independent of width and tone.
    for i,fraction in enumerate((.25,.5,.75,1.)):
        x=.6+i*11.8
        p.depth(x,22.0,x+11.1,29.3,fraction)
        p.text(x+5.55,23.05,'H='+format(p.relief*fraction,'.2f')+' mm',2.8,bold=True)
        for j,w in enumerate((.08,.12,.20,.40)):
            p.segment(x+1.1+j*1.35,24.5,x+1.1+j*1.35,28.2,w)
        for j,d in enumerate((.08,.12,.20,.40)):
            p.dot(x+7+j*.85,26.35,d)
        p.rect(x+6.6,27.2,x+10.4,28.3)
        p.segment(x+7,27.75,x+10,27.75,.12,False)


# Exact area of a circular dot clipped to its square cell, normalized by pitch.
_RADII=np.linspace(0,math.sqrt(.5),4097)
_AREAS=np.pi*_RADII**2
_r=_RADII[ _RADII>.5 ]
_AREAS[_RADII>.5]-=4*(_r**2*np.arccos(.5/_r)-.5*np.sqrt(_r**2-.25))
_AREAS=np.clip(_AREAS,0,1)


def screen(p,x0,t0,x1,t1,shape,lpi,angle,mode='ramp'):
    idx,X,T=p.region(x0,t0,x1,t1)
    pitch=25.4/lpi
    a=math.radians(angle); c,k=math.cos(a),math.sin(a)
    X=X-x0; T=T-t0
    U=c*X+k*T; V=-k*X+c*T
    du=(U+pitch/2)%pitch-pitch/2
    dv=(V+pitch/2)%pitch-pitch/2
    cx=X-c*du+(0 if shape=='line' else k*dv)
    ct=T-k*du-(0 if shape=='line' else c*dv)
    if mode=='radial':
        tone=np.clip(1-np.hypot((cx-(x1-x0)/2)/((x1-x0)/2),(ct-(t1-t0)/2)/((t1-t0)/2)),0,1)
    elif mode=='half':
        tone=np.full(du.shape,.5)
    else:
        tone=np.clip(cx/(x1-x0),0,1)
        if mode=='steps':
            # 11 equal-width patches (0,10,...,100%), sampled at cell centres.
            tone=np.clip(np.floor(tone*11),0,10)/10
    if shape=='circle':
        d=np.hypot(du,dv); r=pitch*np.interp(tone,_AREAS,_RADII)
    elif shape=='square':
        d=np.maximum(abs(du),abs(dv)); r=pitch*np.sqrt(tone)/2
    elif shape=='diamond':
        d=abs(du)+abs(dv)
        r=pitch*np.where(tone<=.5,np.sqrt(tone/2),1-np.sqrt((1-tone)/2))
    else:
        d=abs(du); r=pitch*tone/2
    p.ink[idx]=(tone>=1)|((tone>0)&(d<=r))


def raster(p):
    p.text(24,.95,'AM SCREENS / TONE / ANGLE / LPI',3.3,bold=True)
    x0,x1=7.5,47.3
    for i in range(11):
        p.text(x0+(i+.5)*(x1-x0)/11,2.45,str(i*10),2.5)
    for row,shape in enumerate(('circle','square','diamond','line')):
        t=3.25+row*4.15
        p.text(3.75,t+.65,shape.upper(),2.6,bold=True)
        p.text(3.75,t+2.65,'RAMP',2.3)
        screen(p,x0,t,x1,t+1.65,shape,50,45,'steps')
        screen(p,x0,t+1.9,x1,t+3.75,shape,50,45,'ramp')
    p.text(18.5,20.55,'50% CIRCLE / LPI x ANGLE',2.9,bold=True)
    for col,lpi in enumerate((35,50,65)):
        x=5.1+col*9.85
        p.text(x+4.55,21.6,str(lpi)+' LPI',2.5)
        for row,angle in enumerate((0,15,45)):
            t=22.3+row*2.35
            if col==0:p.text(2.6,t+.95,str(angle)+'°',2.5)
            screen(p,x,t,x+9.1,t+2.0,'circle',lpi,angle,'half')
    p.text(40.9,21.6,'RADIAL 50 LPI',2.6,bold=True)
    screen(p,35.0,22.3,47.3,29.0,'circle',50,45,'radial')


def printing_calibration(s,mode):
    from engine import grid
    s.validate()
    if mode not in PRINT_MODES:
        raise ValueError('Nieznany arkusz drukarski.')
    full=mode=='print-full'
    w,h=(96.,60.) if full else (PANEL_W,PANEL_H)
    x,y=grid(w,h,s.step)
    ink=np.zeros((len(y),len(x)),bool)
    local=np.full(ink.shape,s.relief,np.float32)
    floor=np.full(ink.shape,s.base,np.float32)
    layout=zip(PANELS,((0,30),(48,30),(0,0),(48,0))) if full else [(mode,(0,0))]
    for kind,(ox,oy) in layout:
        ix=np.flatnonzero((x>=ox-1e-8)&(x<=ox+PANEL_W+1e-8))
        iy=np.flatnonzero((y>=oy-1e-8)&(y<=oy+PANEL_H+1e-8))
        p=Panel(x[ix]-ox,y[iy]-oy,s.relief,s.base)
        if kind=='print-sans': typography(p,'sans')
        elif kind=='print-serif': typography(p,'serif')
        elif kind=='print-lines': lines(p)
        else: raster(p)
        idx=np.ix_(iy,ix)
        a,b,c=p.finish()
        ink[idx]|=a
        local[idx]=np.minimum(local[idx],b)
        floor[idx]=np.maximum(floor[idx],c)
    if s.mirror:
        ink,local,floor=(a[:,::-1].copy() for a in (ink,local,floor))
    return x,y,ink,local,floor
