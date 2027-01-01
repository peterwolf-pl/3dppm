from io import BytesIO
from pathlib import Path
import json, zipfile
import numpy as np
import pytest
import trimesh
from engine import mesh
from type_tiles import TypeSettings, layout, tile, module_count, filename

def test_sizes_and_baseline():
    assert [module_count(v) for v in (7.8,7.81,15.8,15.81)]==[1,2,2,3]
    s=TypeSettings(text='iWĄg i',pt=12,step=.05)
    f,recs,info=layout(s)
    assert len(recs)==5 and recs[0]['count']==2
    assert len({r['rows'] for r in recs})==1
    assert len({r['baseline_mm'] for r in recs})==1
    assert len({r['printing_z_mm'] for r in recs})==1
    assert all(np.isclose(r['width_mm'],8*r['cols']-.2) for r in recs)
    s.pt=48
    _,big,_=layout(s)
    assert big[1]['cols']>recs[1]['cols']
    assert big[1]['rows']>recs[1]['rows']
    s.cols=1
    with pytest.raises(ValueError): layout(s)

def test_mirror_plane_and_socket_mesh():
    s=TypeSettings(text='F',pt=12,step=.05,adaptive=False,mirror=False,cols=2)
    f,recs,_=layout(s);r=recs[0]
    x,y,ink,H,B=tile(s,f,r)
    assert ink.any() and np.all(H[ink]==np.float32(s.body+s.relief))
    assert np.all(H[~ink]<np.float32(s.body+s.relief))
    assert np.isclose(B.max(),s.socket_depth)
    for cx in (3.9,11.9):
        assert np.isclose(B[np.argmin(abs(y-3.9)),np.argmin(abs(x-cx))],s.socket_depth)
    assert not B[0].any() and not B[-1].any()
    assert np.all(H-B>=.8)
    s.mirror=True
    xx,yy,ii,HH,BB=tile(s,f,r)
    assert np.array_equal(ink[:,::-1],ii)
    assert np.array_equal(B,BB)
    V,F=mesh(H,x,y,bottom=B)
    m=trimesh.Trimesh(V,F,process=False)
    assert m.is_watertight and m.is_winding_consistent and m.volume>0
    assert np.isclose(m.bounds[1,2],s.body+s.relief)

def test_blank_tile_and_http_zip():
    from fastapi.testclient import TestClient
    from app import app,DOWNLOADS
    s=TypeSettings(text='A A',step=.1,adaptive=False)
    f,rs,_=layout(s)
    _,_,ink,H,B=tile(s,f,rs[1])
    assert not ink.any() and np.allclose(H,s.body)
    client=TestClient(app)
    assert client.get('/type-tiles').status_code==200
    def req(action,fmt='stl'):
        return client.post('/type-tiles/generate',data={'settings':json.dumps(vars(s)),'action':action,'format':fmt})
    p=req('preview');assert p.status_code==200,p.text
    assert p.json()['glyphs'][0]['count']==2
    assert req('mesh').status_code==200
    for fmt in ('stl','3mf'):
        r=req('export-set',fmt);assert r.status_code==200,r.text
        info=r.json()
        try:
            d=client.get(info['download']);assert d.status_code==200
            with zipfile.ZipFile(BytesIO(d.content)) as z:
                assert z.testzip() is None
                assert set(z.namelist())=={filename(r)+'.'+fmt for r in rs}|{'manifest.json','README.txt'}
                m=json.loads(z.read('manifest.json'))
                assert m['glyphs'][0]['count']==2
        finally:
            (Path(DOWNLOADS.name)/(info['download'].split('/')[-1]+'.zip')).unlink(missing_ok=True)
