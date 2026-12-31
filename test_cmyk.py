from io import BytesIO
import json
import zipfile
import numpy as np
from PIL import Image
from engine import Settings, mesh
from cmyk import separate, masks, channel_heights, composite, registration, screen_channel
from app import compute_cmyk

def png(color):
    b=BytesIO()
    Image.new('RGB',(16,12),color).save(b,format='PNG')
    return b.getvalue()

def test_rgb_and_native_cmyk():
    for rgb,expected in [((0,0,0),(0,0,0,1)),((255,255,255),(0,0,0,0)),
                         ((0,255,255),(1,0,0,0)),((255,0,255),(0,1,0,0)),
                         ((255,255,0),(0,0,1,0))]:
        a,method=separate(Image.new('RGB',(1,1),rgb),1,4)
        assert np.allclose(a[0,0],expected)
    a,method=separate(Image.new('CMYK',(1,1),(255,128,64,32)),1,4)
    assert np.allclose(a[0,0],np.array([255,128,64,32])/255)
    assert method=='native CMYK'
    a,_=separate(Image.new('CMYK',(1,1),(255,255,255,255)),1,2)
    assert np.isclose(a.sum(),2) and a[0,0,3]==1

def test_registered_and_mirrored_planes():
    s=Settings(width=8,margin=1,step=.05,base=1.5,relief=1,screen='circle',mirror=False,adaptive=False)
    data=png((0,255,255))
    x,y,plates,info=masks(s,data,'color.png')
    assert info['margin']==3
    reg=registration(x,y,3)
    assert reg.any()
    for ch in 'MYK':
        assert np.array_equal(plates[ch],reg)
    assert plates['C'].sum()>reg.sum()
    for ink in plates.values():
        H=channel_heights(s,x,y,ink)
        assert np.all(H[ink]==np.float32(2.5))
        assert np.all(H[~ink]<2.5)
    s.mirror=True
    xx,yy,mirrored,_=masks(s,data,'color.png')
    assert np.array_equal(x,xx) and np.array_equal(y,yy)
    for ch in 'CMYK':
        assert np.array_equal(plates[ch][:,::-1],mirrored[ch])

def test_native_blank_channel_and_composite():
    s=Settings(width=4,step=.05,screen='circle',adaptive=False,mirror=False)
    x,y,plates,_=masks(s,png((255,255,0)),'yellow.png',{'marks':False})
    assert not plates['K'].any()
    assert plates['Y'].any()
    H=channel_heights(s,x,y,plates['K'])
    assert np.all(H==np.float32(s.base))
    V,F=mesh(H,x,y)
    assert len(V)>0 and len(F)>0
    im=composite(plates)
    assert np.all(im[plates['Y']]==[255,255,0])

def test_four_plate_archive():
    s=Settings(width=4,step=.1,screen='circle',adaptive=False,mirror=False)
    response=compute_cmyk(vars(s),png((0,255,255)),'cyan.png','export-all','stl',{'marks':False},None)
    try:
        with zipfile.ZipFile(response.path) as z:
            assert set(z.namelist())=={'3DPPM-C.stl','3DPPM-M.stl','3DPPM-Y.stl','3DPPM-K.stl','manifest.json'}
            m=json.loads(z.read('manifest.json'))
            assert m['channels']['C']['blank'] is False
            assert m['channels']['K']['blank'] is True
            assert np.isclose(m['nominal_print_z_mm'],s.base+s.relief)
    finally:
        from pathlib import Path
        Path(response.path).unlink(missing_ok=True)


def test_http_zip_download_both_formats():
    from fastapi.testclient import TestClient
    from app import app, DOWNLOADS
    from pathlib import Path
    client=TestClient(app)
    s=Settings(width=4,step=.1,screen='circle',adaptive=False,mirror=False)
    for fmt in ('stl','3mf'):
        r=client.post('/generate',data={'mode':'cmyk','action':'export-all-download','format':fmt,
            'settings':json.dumps(vars(s)),'cmyk':json.dumps({'marks':False})},
            files={'file':('cyan.png',png((0,255,255)),'image/png')})
        assert r.status_code==200,r.text
        info=r.json()
        try:
            d=client.get(info['download'])
            assert d.status_code==200
            assert d.headers['content-type']=='application/zip'
            assert '3DPPM-CMYK.zip' in d.headers['content-disposition']
            assert len(d.content)==info['bytes']
            with zipfile.ZipFile(BytesIO(d.content)) as z:
                assert z.testzip() is None
                assert set(z.namelist())=={f'3DPPM-{ch}.{fmt}' for ch in 'CMYK'}|{'manifest.json'}
                if fmt=='3mf':
                    with zipfile.ZipFile(BytesIO(z.read('3DPPM-C.3mf'))) as plate:
                        assert plate.testzip() is None
                        assert '3D/3dmodel.model' in plate.namelist()
            assert client.get(info['download']).status_code==200
        finally:
            (Path(DOWNLOADS.name)/(info['download'].split('/')[-1]+'.zip')).unlink(missing_ok=True)
    assert client.get('/download/not-a-token').status_code==404
