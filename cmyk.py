"""Four-colour relief plates. All geometry uses one physical grid."""
from dataclasses import replace
from io import BytesIO
import math
import numpy as np
from PIL import Image, ImageCms
from scipy.ndimage import map_coordinates
from engine import read_art_image, heights
from printing_calibration import _AREAS, _RADII

CHANNELS='CMYK'
DEFAULT_ANGLES=(15.,75.,0.,45.)

def separate(im,gcr=1.,tac=3.,profile=None):
    """Preserve native CMYK; optionally convert RGB with a supplied output ICC."""
    if im.mode=='CMYK':
        if profile: raise ValueError('Plik jest już CMYK. Usuń profil wyjściowy, aby zachować separacje.')
        values=np.asarray(im,dtype=np.float32)/255
        method='native CMYK'
    else:
        rgba=im.convert('RGBA')
        white=Image.new('RGBA',rgba.size,'white'); white.alpha_composite(rgba)
        rgb=white.convert('RGB')
        embedded=im.info.get('icc_profile')
        src=ImageCms.ImageCmsProfile(BytesIO(embedded)) if embedded and im.mode in ('RGB','RGBA') else ImageCms.createProfile('sRGB')
        if profile:
            dst=ImageCms.ImageCmsProfile(BytesIO(profile))
            try:
                converted=ImageCms.profileToProfile(rgb,src,dst,renderingIntent=1,outputMode='CMYK')
            except Exception as e:
                raise ValueError('Profil wyjściowy musi być poprawnym profilem CMYK.') from e
            values=np.asarray(converted,dtype=np.float32)/255
            method='ICC CMYK'
        else:
            if embedded and im.mode in ('RGB','RGBA'):
                rgb=ImageCms.profileToProfile(rgb,src,ImageCms.createProfile('sRGB'),outputMode='RGB')
            cmy=1-np.asarray(rgb,dtype=np.float32)/255
            k=cmy.min(axis=2)*gcr
            cmy=(cmy-k[:,:,None])/np.maximum(1-k[:,:,None],1e-8)
            values=np.concatenate((cmy,k[:,:,None]),axis=2)
            method='RGB / simple GCR'
    # Optional total-area cap: keep K, proportionally reduce CMY. 400% leaves channels intact.
    k=values[:,:,3]
    cmy=values[:,:,:3]
    cmy*=np.minimum(1,np.maximum(0,tac-k)/np.maximum(cmy.sum(axis=2),1e-8))[:,:,None]
    return np.clip(values,0,1),method

def registration(x,y,margin):
    X,Y=np.meshgrid(x,y,sparse=True)
    mask=np.zeros((len(y),len(x)),bool)
    for cx in (margin/2,x[-1]-margin/2):
        for cy in (margin/2,y[-1]-margin/2):
            dx,dy=abs(X-cx),abs(Y-cy)
            mask|=((dx<=.9)&(dy<=.12))|((dy<=.9)&(dx<=.12))
    return mask

def screen_channel(tone,x,y,s,angle):
    X,Y=np.meshgrid(x,y,sparse=True)
    a=math.radians(angle); c,k=math.cos(a),math.sin(a); p=s.pitch
    U=c*X+k*Y; V=-k*X+c*Y
    du=(U+p/2)%p-p/2; dv=(V+p/2)%p-p/2
    cx=X-c*du+(0 if s.screen=='line' else k*dv)
    cy=Y-k*du-(0 if s.screen=='line' else c*dv)
    t=np.clip(map_coordinates(tone,[cy/(y[1]-y[0]),cx/(x[1]-x[0])],order=1,mode='nearest'),0,1)
    if s.screen=='circle':
        d=np.hypot(du,dv); r=p*np.interp(t,_AREAS,_RADII)
    elif s.screen=='square':
        d=np.maximum(abs(du),abs(dv)); r=p*np.sqrt(t)/2
    elif s.screen=='diamond':
        d=abs(du)+abs(dv); r=p*np.where(t<=.5,np.sqrt(t/2),1-np.sqrt((1-t)/2))
    else:
        d=abs(du); r=p*t/2
    if s.dot>0:
        r=np.minimum(r,s.dot/2)
        return (t>0)&(d<=r)
    return (t>=1)|((t>0)&(d<=r))

def masks(s,data,name,options=None,profile=None):
    options=options or {}
    angles=tuple(float(v) for v in options.get('angles',DEFAULT_ANGLES))
    gcr=float(options.get('gcr',100))/100
    tac=float(options.get('tac',400))/100
    marks=options.get('marks',True)
    if len(angles)!=4 or not all(math.isfinite(v) and 0<=v<=180 for v in angles):
        raise ValueError('Wymagane cztery kąty rastra od 0 do 180 stopni.')
    if not (0<=gcr<=1 and 1<=tac<=4) or not isinstance(marks,bool):
        raise ValueError('Nieprawidłowy GCR, TAC lub znaczniki.')
    # Marks are outside the artwork, so enlarge all four plates equally if necessary.
    s=replace(s,margin=max(s.margin,3.) if marks else s.margin,
              screen='circle' if s.screen=='none' else s.screen)
    x,y,h,im=read_art_image(data,name,s)
    values,method=separate(im,gcr,tac,profile)
    X,Y=np.meshgrid(x,y,sparse=True)
    px=(X-s.margin)/s.width*values.shape[1]-.5
    py=(Y-s.margin)/h*values.shape[0]-.5
    coords=np.broadcast_arrays(py,px)
    area=(X>=s.margin)&(X<=s.margin+s.width)&(Y>=s.margin)&(Y<=s.margin+h)
    reg=registration(x,y,s.margin) if marks else False
    result={}
    for i,channel in enumerate(CHANNELS):
        tone=map_coordinates(values[::-1,:,i],coords,order=1,mode='nearest')
        ink=(screen_channel(tone,x,y,s,angles[i])&area)|reg
        # Mirror only after screening: configured angles refer to the impression.
        result[channel]=ink[:,::-1].copy() if s.mirror else ink
    info={'method':method,'angles':list(angles),'gcr':gcr*100,'tac':tac*100,
          'marks':marks,'margin':s.margin,'pitch':s.pitch,'lpi':25.4/s.pitch,
          'shape':s.screen,'mirror':s.mirror}
    return x,y,result,info

def channel_heights(s,x,y,ink):
    # A truly unused separation without register marks remains a blank base.
    if not ink.any(): return np.full(ink.shape,s.base,np.float32)
    return heights(ink,x,y,s)

def composite(plates):
    # Idealized subtractive preview of actual binary screen masks, not a press proof.
    c,m,y,k=(~plates[ch] for ch in CHANNELS)
    return np.stack((c&k,m&k,y&k),axis=2).astype(np.uint8)*255
