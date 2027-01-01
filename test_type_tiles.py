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


@pytest.mark.parametrize('cols,rows',[(1,1),(2,1),(3,1),(1,3),(2,2),(3,2)])
def test_hollow_underside(cols,rows):
    s=TypeSettings(text='A',pt=8,cols=cols,rows=rows,step=.075,
                   adaptive=False,mounting='hollow')
    f,rs,_=layout(s);r=rs[0]
    x,y,ink,H,B=tile(s,f,r)
    def at(a,b):
        return B[np.argmin(abs(y-b)),np.argmin(abs(x-a))]
    assert np.isclose(B.max(),s.socket_depth)
    assert np.all(B[[0,-1],:]==0) and np.all(B[:,[0,-1]]==0)
    assert np.all(H[ink]==np.float32(s.body+s.relief))
    for j in range(rows):
        for i in range(cols):
            cx,cy=3.9+8*i,3.9+8*j
            # Nominal stud centres and near-edge points must remain clear.
            for dx,dy in ((0,0),(2,0),(-2,0),(0,2),(0,-2)):
                assert np.isclose(at(cx+dx,cy+dy),s.socket_depth)
    if rows==1 and cols>1:
        assert at(7.9,3.9)==0
    if cols==1 and rows>1:
        assert at(3.9,7.9)==0
    if cols>1 and rows>1:
        assert np.isclose(at(7.9,7.9),s.socket_depth)  # open centre of tube
        assert at(7.9+2.8,7.9)<.1                  # solid annular wall
    assert np.all(H-B>=.8)
    V,F=mesh(H,x,y,bottom=B)
    m=trimesh.Trimesh(V,F,process=False)
    assert m.is_watertight and m.is_winding_consistent and m.volume>0
    s.mounting='socket'
    _,_,ii,HH,BB=tile(s,f,r)
    assert np.array_equal(ink,ii) and np.array_equal(H,HH)
    vv,ff=mesh(HH,x,y,bottom=BB)
    solid=trimesh.Trimesh(vv,ff,process=False)
    assert m.volume<solid.volume


def test_hollow_http_export():
    from fastapi.testclient import TestClient
    from app import app
    s=TypeSettings(text='A',cols=2,rows=2,step=.1,adaptive=False,mounting='hollow')
    c=TestClient(app)
    data={'settings':json.dumps(vars(s)),'action':'mesh','format':'stl'}
    r=c.post('/type-tiles/generate',data=data)
    assert r.status_code==200,r.text
    import struct
    nv,nf,w,h,z=struct.unpack_from('<IIfff',r.content)
    assert len(r.content)==20+12*(nv+nf)
    v=np.frombuffer(r.content,dtype='<f4',count=nv*3,offset=20).reshape(-1,3)
    assert np.any(np.isclose(v[:,2],s.socket_depth))
    data['action']='export'
    r=c.post('/type-tiles/generate',data=data)
    assert r.status_code==200,r.text
    m=trimesh.load(BytesIO(r.content),file_type='stl',force='mesh')
    assert m.is_watertight and m.is_winding_consistent
