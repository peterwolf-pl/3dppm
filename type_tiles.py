"""Modular letterpress type on stud-compatible tiles (mm, PostScript points)."""
from dataclasses import dataclass, asdict
from io import BytesIO
import math
import unicodedata
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from engine import Settings, grid, heights, mesh
from printing_calibration import font as installed_font
from local_fonts import load_face

PITCH=8.
BODY_GAP=.2
SAMPLES=100
MAX_GLYPHS=128
MAX_MODULES=12

@dataclass
class TypeSettings:
    text: str='ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789ĄĆĘŁŃÓŚŹŻąćęłńóśźż'
    family: str='serif'
    weight: str='regular'
    local_font_id: str=''
    pt: float=12.
    body: float=3.2
    relief: float=.45
    margin: float=.5
    step: float=.025
    angle: float=65.
    support_angle: float=30.
    adaptive: bool=True
    min_relief: float=.12
    ratio: float=2.
    mirror: bool=True
    rows: int=0
    cols: int=0
    mounting: str='socket'
    bore: float=4.9
    socket_depth: float=1.8
    chamfer: float=.12
    wall: float=1.0
    rib: float=.85
    tube_wall: float=.85

    def validate(self):
        for k,v in asdict(self).items():
            if isinstance(v,(int,float)) and not math.isfinite(v):
                raise ValueError('Nieprawidłowy parametr: '+k)
        if not (isinstance(self.text,str) and len(self.text)<=10000 and 2<=self.pt<=120 and .01<=self.step<=.15 and .1<=self.margin<=5):
            raise ValueError('Punktacja 2–120 pt, krok 0,01–0,15 mm, margines 0,1–5 mm.')
        if not (2.5<=self.body<=12 and .05<=self.relief<=3 and .01<=self.min_relief<=self.relief):
            raise ValueError('Nieprawidłowa wysokość płytki lub reliefu.')
        if not (5<=self.support_angle<self.angle<90 and .1<=self.ratio<=20):
            raise ValueError('Kąt podbudowy musi być mniejszy niż kąt reliefu.')
        if not (isinstance(self.rows,int) and isinstance(self.cols,int) and 0<=self.rows<=MAX_MODULES and 0<=self.cols<=MAX_MODULES):
            raise ValueError('Liczba modułów: 0 (auto) lub 1–12.')
        if self.family not in ('serif','sans') or self.weight not in ('regular','bold') or self.mounting not in ('socket','hollow','flat'):
            raise ValueError('Nieprawidłowy krój lub sposób mocowania.')
        if not (4.5<=self.bore<=5.4 and 1.5<=self.socket_depth<=2.4 and 0<=self.chamfer<=.3):
            raise ValueError('Średnica gniazda 4,5–5,4 mm, głębokość 1,5–2,4 mm.')
        if self.mounting in ('socket','hollow') and self.body-self.socket_depth<.8:
            raise ValueError('Pozostaw minimum 0,8 mm materiału nad gniazdem.')
        if not (.7<=self.wall<=1.4 and .6<=self.rib<=1.4 and .6<=self.tube_wall<=1.3):
            raise ValueError('Nieprawidłowa grubość ścianki, żebra lub tulei.')
        if self.mounting=='hollow':
            if self.wall>3.9-self.bore/2+1e-8:
                raise ValueError('Ścianka jest zbyt gruba dla wybranej średnicy wypustki.')
            if min(self.wall,self.rib,self.tube_wall)<4*self.step:
                raise ValueError('Zmniejsz krok XY: ścianki, żebra i tuleje wymagają co najmniej 4 kroków siatki.')
        if not isinstance(self.local_font_id,str) or len(self.local_font_id) not in (0,32):
            raise ValueError('Nieprawidłowy identyfikator fontu lokalnego.')
        if not isinstance(self.mirror,bool) or not isinstance(self.adaptive,bool):
            raise ValueError('Nieprawidłowa opcja.')

def get_font(s,data=None):
    if s.local_font_id:
        if data: raise ValueError('Wybierz font lokalny albo plik TTF/OTF, nie oba jednocześnie.')
        return load_face(s.local_font_id,round(s.pt*25.4/72*SAMPLES))
    if data:
        try:
            return ImageFont.truetype(BytesIO(data),round(s.pt*25.4/72*SAMPLES))
        except Exception as e:
            raise ValueError('Nie można otworzyć fontu TTF/OTF.') from e
    return installed_font(s.pt,s.family,s.weight=='bold')

def characters(text):
    text=unicodedata.normalize('NFC',text)
    result={}
    for ch in text:
        if ch in '\r\n\t': continue
        if unicodedata.category(ch).startswith('C') or unicodedata.combining(ch):
            raise ValueError('Użyj pojedynczych znaków Unicode bez osobnych znaków łączących.')
        result[ch]=result.get(ch,0)+1
    if not result or len(result)>MAX_GLYPHS:
        raise ValueError('Wprowadź od 1 do 128 różnych znaków.')
    return result

def module_count(mm):
    return max(1,math.ceil((mm+BODY_GAP-1e-8)/PITCH))

def layout(s,data=None):
    s.validate()
    f=get_font(s,data)
    counts=characters(s.text)
    ascent,descent=(v/SAMPLES for v in f.getmetrics())
    # Keep one baseline for the entire type case and leave room for shoulders.
    slope=math.tan(math.radians(s.support_angle if s.adaptive else s.angle))
    setback=max(s.margin,s.relief/slope+2*s.step)
    metrics={}
    for ch,count in counts.items():
        l,t,r,b=(v/SAMPLES for v in f.getbbox(ch,anchor='ls'))
        advance=f.getlength(ch)/SAMPLES
        ascent=max(ascent,-t); descent=max(descent,b)
        metrics[ch]=(l,t,r,b,advance,count)
    need_rows=module_count(ascent+descent+2*setback)
    rows=s.rows or need_rows
    if rows<need_rows: raise ValueError(f'Font wymaga co najmniej {need_rows} rzędów. Nie zmniejszam punktacji.')
    if rows>MAX_MODULES: raise ValueError('Font przekracza maksymalny rozmiar płytki.')
    h=PITCH*rows-BODY_GAP
    baseline=(h-ascent-descent)/2+descent
    records=[]
    for ch,(l,t,r,b,advance,count) in metrics.items():
        left=min(l,0.); right=max(r,advance)
        need_cols=module_count(right-left+2*setback)
        cols=s.cols or need_cols
        if cols<need_cols: raise ValueError(f'Znak {ch!r} wymaga minimum {need_cols} kolumn. Nie zmniejszam fontu.')
        if cols>MAX_MODULES: raise ValueError(f'Znak {ch!r} przekracza limit modułów.')
        w=PITCH*cols-BODY_GAP
        # Same grid validation as other 3DPPM modules, before allocating images.
        grid(w,h,s.step)
        records.append(dict(char=ch,code=f'U+{ord(ch):04X}',count=count,cols=cols,rows=rows,
            width_mm=w,height_mm=h,advance_mm=advance,glyph_width_mm=max(0,r-l),glyph_height_mm=max(0,b-t),
            baseline_mm=baseline,origin_mm=(w-right+left)/2-left,
            bbox=[l,t,r,b],printing_z_mm=s.body+s.relief))
    return f,records,dict(font=' / '.join(f.getname()),pt=s.pt,em_mm=s.pt*25.4/72,
        pitch_mm=PITCH,body_mm=s.body,relief_mm=s.relief,printing_z_mm=s.body+s.relief,
        baseline_mm=baseline,setback_mm=setback,rows=rows,mounting=s.mounting)

def mask_for(f,record,s,x,y):
    # Rasterize only the glyph bounding box at 100 samples/mm. Font size is never scaled to fit.
    ch=record['char']
    l,t,r,b=f.getbbox(ch,anchor='ls')
    if r<=l or b<=t:
        return np.zeros((len(y),len(x)),bool)
    im=Image.new('L',(r-l+4,b-t+4),0)
    ImageDraw.Draw(im).text((2-l,2-t),ch,font=f,anchor='ls',fill=255)
    ix=np.rint((x-record['origin_mm'])*SAMPLES-l+2).astype(int)
    iy=np.rint((record['baseline_mm']-y)*SAMPLES-t+2).astype(int)
    valid_x=(ix>=0)&(ix<im.width); valid_y=(iy>=0)&(iy<im.height)
    a=np.asarray(im)
    mask=(a[np.ix_(np.clip(iy,0,im.height-1),np.clip(ix,0,im.width-1))]>=128)&valid_y[:,None]&valid_x[None,:]
    if s.mirror: mask=mask[:,::-1].copy()
    return mask

def hollow_surface(x,y,record,s):
    """Open shell with perimeter clutch ribs and inter-stud posts/tubes.

    Designed from the stud lattice, not copied from a proprietary mould.
    A signed solid field is positive inside the shell and gripping features.
    All features connect to the roof; no closed resin-trapping voids.
    """
    w,h=float(x[-1]),float(y[-1])
    X,Y=np.meshgrid(x,y,sparse=True)
    wall=s.wall
    solid=wall-np.minimum(np.minimum(X,w-X),np.minimum(Y,h-Y))
    solid=solid.astype(np.float32)
    R=s.bore/2
    xs=PITCH*(np.arange(record['cols'])+.5)-BODY_GAP/2
    ys=PITCH*(np.arange(record['rows'])+.5)-BODY_GAP/2
    transition=max(s.step*.75,.01)

    def rectangle(x0,y0,x1,y1):
        field=np.minimum(np.minimum(X-x0,x1-X),np.minimum(Y-y0,y1-Y))
        np.maximum(solid,field,out=solid)

    # The tips of the side ribs are tangent to the nominal stud envelope.
    for cx in xs:
        rectangle(cx-s.rib/2,0,cx+s.rib/2,ys[0]-R)
        rectangle(cx-s.rib/2,ys[-1]+R,cx+s.rib/2,h)
    for cy in ys:
        rectangle(0,cy-s.rib/2,xs[0]-R,cy+s.rib/2)
        rectangle(xs[-1]+R,cy-s.rib/2,w,cy+s.rib/2)

    def circular_feature(cx,cy,outer,inner=0.):
        # Local computation: cost scales with each feature, not the whole plate.
        ix=np.flatnonzero(abs(x-cx)<=outer+s.chamfer+transition)
        iy=np.flatnonzero(abs(y-cy)<=outer+s.chamfer+transition)
        r=np.hypot(x[ix][None,:]-cx,y[iy][:,None]-cy)
        field=outer-r
        if inner>0: field=np.minimum(field,r-inner)
        idx=np.ix_(iy,ix)
        solid[idx]=np.maximum(solid[idx],field)

    if len(ys)==1:
        for cx in (xs[:-1]+xs[1:])/2:
            circular_feature(cx,ys[0],PITCH/2-R)
    elif len(xs)==1:
        for cy in (ys[:-1]+ys[1:])/2:
            circular_feature(xs[0],cy,PITCH/2-R)
    else:
        outer=PITCH/math.sqrt(2)-R
        for cx in (xs[:-1]+xs[1:])/2:
            for cy in (ys[:-1]+ys[1:])/2:
                circular_feature(cx,cy,outer,outer-s.tube_wall)

    # Ramped grid wall at the nominal contact contour, bevel at the entrance.
    bottom=s.socket_depth*np.clip(1-solid/transition,0,1)
    if s.chamfer:
        np.maximum(bottom,np.clip(s.chamfer-solid,0,s.chamfer),out=bottom)
    bottom[[0,-1],:]=0
    bottom[:,[0,-1]]=0
    return bottom.astype(np.float32)


def socket_surface(x,y,record,s):
    bottom=np.zeros((len(y),len(x)),np.float32)
    if s.mounting=='flat': return bottom
    if s.mounting=='hollow': return hollow_surface(x,y,record,s)
    # Open circular pockets on the 8 mm grid. Not a replica of the proprietary clutch.
    X,Y=np.meshgrid(x,y,sparse=True)
    radius=s.bore/2
    transition=max(s.step*.75,.01)
    for i in range(record['cols']):
        for j in range(record['rows']):
            cx=PITCH*(i+.5)-BODY_GAP/2
            cy=PITCH*(j+.5)-BODY_GAP/2
            dx=np.flatnonzero(abs(x-cx)<=radius+s.chamfer+transition)
            dy=np.flatnonzero(abs(y-cy)<=radius+s.chamfer+transition)
            r=np.hypot(X[:,dx]-cx,Y[dy,:]-cy)
            # Sample steep shaft edge and a shallow entry bevel. No enclosed void.
            z=np.clip((radius+transition-r)/transition,0,1)*s.socket_depth
            if s.chamfer:
                z=np.maximum(z,np.clip(radius+s.chamfer-r,0,s.chamfer))
            idx=np.ix_(dy,dx)
            bottom[idx]=np.maximum(bottom[idx],z)
    return bottom

def tile(s,f,record):
    x,y=grid(record['width_mm'],record['height_mm'],s.step)
    ink=mask_for(f,record,s,x,y)
    if not ink.any():
        if not record['char'].isspace():
            raise ValueError(f"Znak {record['char']!r} nie ma pola drukującego przy tym kroku XY lub foncie.")
        H=np.full(ink.shape,s.body,np.float32)
    else:
        opts=Settings(base=s.body,relief=s.relief,step=s.step,angle=s.angle,
            support_angle=s.support_angle,adaptive=s.adaptive,min_relief=s.min_relief,ratio=s.ratio)
        H=heights(ink,x,y,opts)
    bottom=socket_surface(x,y,record,s)
    return x,y,ink,H,bottom

def tile_mesh(s,f,record):
    x,y,ink,H,bottom=tile(s,f,record)
    return mesh(H,x,y,bottom=bottom if s.mounting!='flat' else None)

def filename(record):
    return 'type-'+record['code'].replace('+','')+f"-{record['cols']}x{record['rows']}"
