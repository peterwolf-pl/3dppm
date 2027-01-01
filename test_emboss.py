from io import BytesIO
from pathlib import Path
import json, zipfile
import numpy as np
import pytest
import trimesh
from PIL import Image, ImageDraw
from engine import grid,mesh
from emboss import EmbossSettings,pair_from_mask,generate_pair

def fixture(s):
    x,y=grid(12,9,s.step)
    X,Y=np.meshgrid(x,y,sparse=True)
    ink=((X>2)&(X<6)&(Y>2)&(Y<7))|((X>8)&(X<8.3)&(Y>3)&(Y<6))
    return x,y,ink

def test_pair_depth_and_clearance():
    s=EmbossSettings(step=.05,depth=.5,paper=.25,allowance=.03)
    x,y,ink=fixture(s)
    p=pair_from_mask(x,y,ink,s)
    D,M=p['depth'],p['counter']
    assert np.isclose(D.max(),s.depth)
    assert np.all(M<=D+1e-8)
    assert np.all(M[~ink]==0)
    assert np.isclose(p['info']['minimum_vertical_gap_mm'],s.gap)
    assert np.allclose(p['female'][:,::-1],s.female_base+s.depth-D)
    assert np.allclose(p['male'],s.male_base+M)
    # Discrete normal clearance: compare every pair of grid points within g.
    for j in range(-int(s.gap/s.step),int(s.gap/s.step)+1):
        for i in range(-int(s.gap/s.step),int(s.gap/s.step)+1):
            r=np.hypot(i*(x[1]-x[0]),j*(y[1]-y[0]))
            if r>=s.gap: continue
            ya=slice(max(0,-j),min(len(y),len(y)-j))
            yb=slice(max(0,j),min(len(y),len(y)+j))
            xa=slice(max(0,-i),min(len(x),len(x)-i))
            xb=slice(max(0,i),min(len(x),len(x)+i))
            dz=s.gap+D[yb,xb]-M[ya,xa]
            assert np.min(dz)>=np.sqrt(s.gap*s.gap-r*r)-1e-7
    for part in ('female','male'):
        V,F=mesh(p[part],x,y)
        m=trimesh.Trimesh(V,F,process=False)
        assert m.is_watertight and m.is_winding_consistent and m.volume>0

def test_thicker_paper_shrinks_counter_and_deboss_flips_other_part():
    s=EmbossSettings(step=.05,paper=.15)
    x,y,ink=fixture(s)
    a=pair_from_mask(x,y,ink,s)
    s.paper=.45
    b=pair_from_mask(x,y,ink,s)
    assert np.array_equal(a['depth'],b['depth'])
    assert np.all(b['counter']<=a['counter']+1e-6)
    assert np.any(b['counter']<a['counter']-.01)
    s.effect='deboss'
    c=pair_from_mask(x,y,ink,s)
    assert np.array_equal(c['female'],b['female'][:,::-1])
    assert np.array_equal(c['male'],b['male'][:,::-1])

def test_import_and_http_exports():
    from fastapi.testclient import TestClient
    from app import app,DOWNLOADS
    im=Image.new('L',(80,60),255)
    ImageDraw.Draw(im).rectangle((10,10,40,45),fill=0)
    b=BytesIO();im.save(b,format='PNG');data=b.getvalue()
    s=EmbossSettings(width=8,step=.1,margin=2)
    x,y,p=generate_pair(data,'test.png',s)
    assert np.isclose(p['depth'].max(),s.depth)
    svg=b'<svg xmlns="http://www.w3.org/2000/svg" width="80" height="60"><rect x="10" y="10" width="30" height="35" fill="black"/></svg>'
    assert generate_pair(svg,'test.svg',s)[2]['ink'].any()
    client=TestClient(app)
    assert client.get('/emboss').status_code==200
    def request(action,fmt='stl',part='female'):
        return client.post('/emboss/generate',data={'settings':json.dumps(vars(s)),'action':action,'format':fmt,'part':part},files={'file':('test.png',data,'image/png')})
    preview=request('preview'); assert preview.status_code==200,preview.text
    assert preview.json()['femaleProfiles']
    assert request('mesh',part='male').status_code==200
    for fmt in ('stl','3mf'):
        r=request('export-pair',fmt);assert r.status_code==200,r.text
        info=r.json()
        try:
            d=client.get(info['download']);assert d.status_code==200
            assert '3DPPM-emboss.zip' in d.headers['content-disposition']
            with zipfile.ZipFile(BytesIO(d.content)) as archive:
                assert archive.testzip() is None
                assert set(archive.namelist())=={f'3DPPM-female.{fmt}',f'3DPPM-male.{fmt}','manifest.json','README.txt'}
                m=json.loads(archive.read('manifest.json'))
                assert np.isclose(m['gap_mm'],s.gap)
        finally:
            (Path(DOWNLOADS.name)/(info['download'].split('/')[-1]+'.zip')).unlink(missing_ok=True)
