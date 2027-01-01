"""Printing plate geometry. All dimensions in mm; ink-bearing tops share one Z."""
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import math, struct, zipfile
import numpy as np
from scipy.ndimage import distance_transform_edt, map_coordinates
from skimage.morphology import medial_axis
from PIL import Image, ImageOps

MAX_NODES = 4_000_000
BUILD_XY = (302.0, 162.0)

@dataclass
class Settings:
    width: float = 40.0
    margin: float = 1.0
    step: float = .025
    base: float = 1.5
    relief: float = .8
    angle: float = 65.0
    support_angle: float = 20.0
    adaptive: bool = True
    ratio: float = 2.0
    min_relief: float = .12
    mirror: bool = True
    threshold: float = .5
    screen: str = 'none'
    pitch: float = .5
    dot: float = 0.0
    screen_angle: float = 45.0

    def validate(self):
        if not all(math.isfinite(v) for v in vars(self).values() if isinstance(v,(int,float))):
            raise ValueError('Parametry muszą być liczbami skończonymi.')
        if not (.01 <= self.step <= .25 and .1 <= self.base <= 20 and .05 <= self.relief <= 5 and .01 <= self.min_relief <= self.relief):
            raise ValueError('Nieprawidłowy krok, podstawa lub relief.')
        if not (5 <= self.support_angle < self.angle < 90 and self.ratio > 0 and self.margin >= .1 and self.width > 0):
            raise ValueError('Wymagany kąt podbudowy < kąt reliefu < 90°, dodatnie wymiary.')
        if not (0 <= self.threshold <= 1 and self.pitch >= 2*self.step and self.dot >= 0):
            raise ValueError('Nieprawidłowe parametry rastra. Skok punktów ≥ 2 kroki siatki.')
        if self.screen not in ('none','circle','square','diamond','line'):
            raise ValueError('Nieznany typ rastra.')


def grid(w,h,step):
    if not (0 < w <= BUILD_XY[0] and 0 < h <= BUILD_XY[1]):
        raise ValueError('Matryca nie mieści się w polu 302 × 162 mm.')
    nx,ny = math.ceil(w/step)+1, math.ceil(h/step)+1
    if nx*ny > MAX_NODES:
        raise ValueError(f'Siatka {nx*ny:,} węzłów przekracza limit MVP {MAX_NODES:,}. Zwiększ krok lub podziel matrycę.')
    return np.linspace(0,w,nx),np.linspace(0,h,ny)


def read_art_image(data: bytes, filename: str, s: Settings):
    s.validate()
    suffix=Path(filename).suffix.lower()
    if suffix == '.svg':
        import cairosvg
        # First resolve SVG aspect ratio, then render directly at requested sampling density.
        sample=Image.open(BytesIO(cairosvg.svg2png(bytestring=data,output_width=1000)))
        h=s.width*sample.height/sample.width
        x,y=grid(s.width+2*s.margin,h+2*s.margin,s.step)
        im=Image.open(BytesIO(cairosvg.svg2png(bytestring=data, output_width=max(2,round(s.width/(x[1]-x[0]))),output_height=max(2,round(h/(y[1]-y[0]))))))
    elif suffix == '.pdf':
        import fitz
        with fitz.open(stream=data,filetype='pdf') as doc:
            page=doc[0]; h=s.width*page.rect.height/page.rect.width
            x,y=grid(s.width+2*s.margin,h+2*s.margin,s.step)
            scale=max(s.width/(x[1]-x[0])/page.rect.width,h/(y[1]-y[0])/page.rect.height)
            pix=page.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False)
            im=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
    else:
        im=ImageOps.exif_transpose(Image.open(BytesIO(data)))
        h=s.width*im.height/im.width
        x,y=grid(s.width+2*s.margin,h+2*s.margin,s.step)
    return x,y,h,im


def load_art(data: bytes, filename: str, s: Settings):
    x,y,h,im=read_art_image(data,filename,s)
    rgba=im.convert('RGBA'); white=Image.new('RGBA',rgba.size,'white'); white.alpha_composite(rgba)
    gray=np.asarray(white.convert('L').resize((max(2,round(s.width/(x[1]-x[0]))),max(2,round(h/(y[1]-y[0]))))),dtype=np.float32)
    darkness=1-gray[::-1]/255.0
    X,Y=np.meshgrid(x,y,sparse=True)
    px=(X-s.margin)/s.width*darkness.shape[1]-.5
    py=(Y-s.margin)/h*darkness.shape[0]-.5
    coords=np.broadcast_arrays(py,px)
    tone=map_coordinates(darkness,coords,order=1,mode='nearest')
    area=(X>=s.margin)&(X<=s.margin+s.width)&(Y>=s.margin)&(Y<=s.margin+h)
    tone=np.where(area,tone,0.)
    if s.screen=='none': ink=(tone>=s.threshold)&area
    else: ink=halftone(tone,x,y,s)&area
    if s.mirror: ink=ink[:,::-1].copy()
    return x,y,ink


def halftone(tone,x,y,s):
    X,Y=np.meshgrid(x,y,sparse=True); a=math.radians(s.screen_angle); c=math.cos(a); k=math.sin(a)
    U=c*X+k*Y; V=-k*X+c*Y
    du=(U+s.pitch/2)%s.pitch-s.pitch/2; dv=(V+s.pitch/2)%s.pitch-s.pitch/2
    if s.screen=='line':
        # Sample across the screen line rather than along it.
        cx=X-c*du; cy=Y-k*du
    else:
        cx=X-c*du+k*dv; cy=Y-k*du-c*dv
    t=map_coordinates(tone,[cy/(y[1]-y[0]),cx/(x[1]-x[0])],order=1,mode='constant',cval=0)
    p=s.pitch
    if s.screen=='circle':
        d=np.sqrt(du**2+dv**2); r=p*np.sqrt(t/np.pi)
        # Beyond the isolated-dot regime grow smoothly toward closed cells.
        r=np.where(t>.78,p*(.5+(t-.78)/.22*(math.sqrt(.5)-.5)),r)
    elif s.screen=='square': d=np.maximum(abs(du),abs(dv)); r=p*np.sqrt(t)/2
    elif s.screen=='diamond':
        d=abs(du)+abs(dv); r=np.where(t<=.5,p*np.sqrt(t/2),p*(1-np.sqrt((1-t)/2)))
    else: d=abs(du); r=p*t/2
    if s.dot>0: r=np.minimum(r,s.dot/2)
    return (t>0)&(d<=r)


def calibration(s):
    """Four bands; identical top Z. Depths = 25/50/75/100% of requested relief."""
    s.validate(); x,y=grid(48,30,s.step); X,Y=np.meshgrid(x,y,sparse=True)
    ink=np.zeros((len(y),len(x)),bool); local=np.full(ink.shape,s.relief,np.float32)
    z=s.base+s.relief; floor=np.full(ink.shape,s.base,np.float32)
    # Top-to-bottom physical rows: shallow to deep. No ink on row transitions.
    widths=[.04,.06,.08,.10,.16,.20,.30,.50,.80]
    dots=[.08,.12,.20,.36]; pitch=.64
    dx_step=x[1]-x[0]; dy_step=y[1]-y[0]; eps=1e-9
    for i,frac in enumerate((.25,.5,.75,1.)):
        yc=26.25-7.5*i; h=s.relief*frac
        # Whole zone raised for shallower test relief, with common printing plane.
        zone=np.broadcast_to(abs(Y-yc)<3.75,ink.shape)
        local[zone]=h; floor[zone]=z-h
        band=abs(Y-yc)<=2.35
        for j,w in enumerate(widths):
            left=round((1.4+j*1.65-w/2)/dx_step)*dx_step
            ink |= band & (X>=left-eps) & (X<=left+w+eps)
        for k,shape in enumerate(('circle','square','diamond')):
            for j,d in enumerate(dots):
                xc=round((17.0+(k*4+j)*2.57)/dx_step)*dx_step
                ydot=round(yc/dy_step)*dy_step
                dx=(X-xc+pitch/2)%pitch-pitch/2; dy=(Y-ydot+pitch/2)%pitch-pitch/2
                a=(abs(X-xc)<1.02)&band
                if shape=='circle': dot=dx**2+dy**2<=(d/2+eps)**2
                elif shape=='square': dot=np.maximum(abs(dx),abs(dy))<=d/2+eps
                else: dot=abs(dx)+abs(dy)<=d/2+eps
                ink |= a&dot
    return x,y,ink,local,floor


def heights(ink,x,y,s,local=None,floor=None):
    if not np.any(ink): raise ValueError('Brak elementów drukujących. Zmień próg lub grafikę.')
    if np.all(ink): raise ValueError('Brak marginesu wokół grafiki.')
    z=s.base+s.relief; dy=y[1]-y[0]; dx=x[1]-x[0]; sampling=(dy,dx)
    slope=math.tan(math.radians(s.angle)); shoulder=math.tan(math.radians(s.support_angle))
    outside=distance_transform_edt(~ink,sampling=sampling)
    H=np.maximum(s.base if floor is None else floor,z-outside*slope).astype(np.float32)
    if s.adaptive:
        # Width from nearest medial-axis point; use physical distance, not just pixel count.
        sk=medial_axis(ink, rng=0)
        dist=distance_transform_edt(ink,sampling=sampling)
        near=distance_transform_edt(~sk,sampling=sampling,return_distances=False,return_indices=True)
        width=np.maximum(min(dx,dy),2*dist[tuple(near)]-max(dx,dy))
        target=np.minimum(s.relief if local is None else local,np.maximum(s.min_relief,s.ratio*width))
        # Quantize to <= 12 support classes. Envelope of cones is continuous.
        q=max(.025,s.relief/12)
        levels=np.minimum(s.relief,np.maximum(s.min_relief,np.floor(target/q)*q))
        for h in np.unique(levels[ink]):
            sources=ink&(levels==h)
            d=distance_transform_edt(~sources,sampling=sampling)
            support=z-h-np.maximum(0,d-h/slope)*shoulder
            np.maximum(H,support,out=H)
    H[ink]=z
    # No unintended new ink plane from numerical rounding.
    H[~ink]=np.minimum(H[~ink],np.float32(z)-1e-5)
    return H


def mesh(H,x,y,bottom=None):
    """Closed manifold with row-adaptive triangulation and shared boundaries.
    Keep every change of slope and the neighbours' breakpoints; compress flat areas.
    """
    ny,nx=H.shape
    if bottom is not None:
        bottom=np.asarray(bottom,dtype=np.float32)
        if bottom.shape!=H.shape or not np.all(np.isfinite(bottom)) or np.any(bottom>=H):
            raise ValueError('Nieprawidłowa dolna powierzchnia modelu.')
    raw=[]
    for i,row in enumerate(H):
        d=np.diff(row.astype(np.float64)); points=np.flatnonzero(np.abs(np.diff(d))>1e-6)+1
        if bottom is not None:
            bd=np.diff(bottom[i].astype(np.float64))
            points=np.union1d(points,np.flatnonzero(np.abs(np.diff(bd))>1e-6)+1)
        raw.append(np.r_[0,points,nx-1].astype(np.int32))
    rows=[np.unique(np.concatenate(raw[max(0,i-1):min(ny,i+2)])) for i in range(ny)]
    counts=np.array([len(r) for r in rows]); offsets=np.r_[0,np.cumsum(counts)]
    vertices=np.empty((offsets[-1],3),np.float32)
    for i,r in enumerate(rows): vertices[offsets[i]:offsets[i+1]]=np.column_stack((x[r],np.full(len(r),y[i]),H[i,r]))
    # Allocate packed indices once, avoiding millions of Python tuples/integers.
    boundary=np.r_[np.arange(offsets[0],offsets[1]),offsets[2:]-1,np.arange(offsets[-1]-2,offsets[-2]-1,-1),offsets[1:-2][::-1]].astype(np.int32)
    top_count=int(2*offsets[-1]-counts[0]-counts[-1]-2*(ny-1))
    faces=np.empty((top_count+3*len(boundary),3),np.int32)
    cursor=0
    for i in range(ny-1):
        a,b=rows[i],rows[i+1]; A=int(offsets[i]); B=int(offsets[i+1])
        u=np.arange(len(a)-1,dtype=np.int32); v=np.arange(len(b)-1,dtype=np.int32)
        # Match the original zipper triangulation, with A advancing first on ties.
        vb=np.searchsorted(b[1:],a[1:],side='left')
        ua=np.searchsorted(a[1:],b[1:],side='right')
        faces[cursor+u+vb]=np.column_stack((A+u,A+u+1,B+vb))
        faces[cursor+v+ua]=np.column_stack((A+ua,B+v+1,B+v))
        cursor+=len(u)+len(v)
    if bottom is not None:
        # Shared triangulation for both sampled surfaces, with outward winding.
        n=len(vertices); bot=vertices.copy()
        for i,r in enumerate(rows): bot[offsets[i]:offsets[i+1],2]=bottom[i,r]
        j=np.arange(len(boundary)); a=boundary; b=boundary[(j+1)%len(boundary)]
        side=np.empty((2*len(j),3),np.int32)
        side[::2]=np.column_stack((b,a,a+n))
        side[1::2]=np.column_stack((b,a+n,b+n))
        top=faces[:cursor]
        return np.vstack((vertices,bot)),np.vstack((top,top[:,::-1]+n,side))
    n=len(vertices); bot=vertices[boundary].copy(); bot[:,2]=0
    center=np.array([[x[-1]/2,y[-1]/2,0]],np.float32)
    vertices=np.vstack((vertices,bot,center)); end=len(vertices)-1
    j=np.arange(len(boundary),dtype=np.int32)
    k=(j+1)%len(boundary); a=boundary; b=boundary[k]; c=n+j; d=n+k
    faces[cursor::3]=np.column_stack((b,a,c))
    faces[cursor+1::3]=np.column_stack((b,c,d))
    faces[cursor+2::3]=np.column_stack((np.full(len(j),end,dtype=np.int32),d,c))
    return vertices,faces



def write_stl(path,V,F):
    record=np.dtype([('normal','<f4',(3,)),('points','<f4',(3,3)),('attr','<u2')])
    with open(path,'wb') as f:
        f.write(b'3DPPM printing plate; millimeters'.ljust(80,b'\0')); f.write(struct.pack('<I',len(F)))
        for start in range(0,len(F),100_000):
            p=V[F[start:start+100_000]]; n=np.cross(p[:,1]-p[:,0],p[:,2]-p[:,0]); l=np.linalg.norm(n,axis=1); n/=np.maximum(l[:,None],1e-20)
            r=np.zeros(len(p),dtype=record); r['normal']=n; r['points']=p; f.write(r.tobytes())


def write_3mf(path,V,F):
    ns='http://schemas.microsoft.com/3dmanufacturing/core/2015/02'
    with zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED,compresslevel=5) as z:
        z.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr('_rels/.rels','<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel" Target="/3D/3dmodel.model"/></Relationships>')
        with z.open('3D/3dmodel.model','w') as f:
            f.write(f'<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xmlns="{ns}"><resources><object id="1" type="model"><mesh><vertices>'.encode())
            for i in range(0,len(V),20_000):
                f.write(''.join(f'<vertex x="{a:.8f}" y="{b:.8f}" z="{c:.8f}"/>' for a,b,c in V[i:i+20_000]).encode())
            f.write(b'</vertices><triangles>')
            for i in range(0,len(F),20_000):
                f.write(''.join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a,b,c in F[i:i+20_000]).encode())
            f.write(b'</triangles></mesh></object></resources><build><item objectid="1"/></build></model>')


def generate(s,data=None,filename='',test=False):
    if isinstance(test,str) and test.startswith('print-'):
        from printing_calibration import printing_calibration
        x,y,ink,local,floor=printing_calibration(s,test)
    elif test: x,y,ink,local,floor=calibration(s)
    else: x,y,ink=load_art(data,filename,s); local=floor=None
    H=heights(ink,x,y,s,local,floor)
    return x,y,ink,H
