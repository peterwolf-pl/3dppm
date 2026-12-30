from io import BytesIO
import numpy as np
from PIL import Image
import trimesh
from engine import Settings, grid, heights, mesh, generate, write_stl, write_3mf


def test_constant_top_and_adaptation():
    s=Settings(step=.025,adaptive=True)
    x,y=grid(5,3,s.step); X,Y=np.meshgrid(x,y)
    ink=((abs(X-1)<.1)&(abs(Y-1.5)<.5))|((abs(X-3)<.5)&(abs(Y-1.5)<.5))
    H=heights(ink,x,y,s); s.adaptive=False; normal=heights(ink,x,y,s)
    assert np.all(H[ink]==np.float32(s.base+s.relief))
    assert np.all(H[~ink]<np.float32(s.base+s.relief))
    assert np.any(H[~ink]>normal[~ink]+.01)
    assert np.min(H)>=s.base-1e-6
    V,F=mesh(H,x,y); m=trimesh.Trimesh(V,F,process=False)
    assert m.is_watertight and m.is_winding_consistent and m.volume>0
    assert np.isclose(m.bounds[1,2],s.base+s.relief)


def test_art_and_halftone(tmp_path):
    image=Image.new('L',(50,25),128); b=BytesIO(); image.save(b,format='PNG')
    for screen in ['circle','square','diamond','line']:
        s=Settings(width=4,step=.05,screen=screen,adaptive=False)
        x,y,ink,H=generate(s,b.getvalue(),'test.png')
        assert 0<ink.sum()<ink.size
        assert np.all(H[ink]==np.float32(s.base+s.relief))
    svg=b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50"><rect x="10" y="10" width="80" height="30" fill="black"/></svg>'
    s=Settings(width=4,step=.05,adaptive=False)
    x,y,ink,H=generate(s,svg,'test.svg'); V,F=mesh(H,x,y)
    for fmt,writer in [('stl',write_stl),('3mf',write_3mf)]:
        p=tmp_path/f'test.{fmt}'; writer(p,V,F); assert p.stat().st_size>100
        m=trimesh.load(p,force='mesh'); assert m.is_watertight and m.is_winding_consistent


def test_calibration_common_plane():
    s=Settings(step=.1,relief=1.,adaptive=False)
    x,y,ink,H=generate(s,test=True)
    assert np.all(H[ink]==np.float32(2.5))
    for row,h in zip([26.25,18.75,11.25,3.75],[.25,.5,.75,1.]):
        iy=np.argmin(abs(y-row)); assert np.isclose(H[iy,0],2.5-h)


def test_calibration_widths_at_20_microns():
    from engine import calibration
    s=Settings(step=.02,relief=1.,adaptive=False)
    x,y,ink,_,_=calibration(s); row=ink[np.argmin(abs(y-26.25))]
    for j,w in enumerate([.04,.06,.08,.10,.16,.20,.30,.50,.80]):
        selected=x[row&(abs(x-(1.4+j*1.65))<.6)]
        assert len(selected)>1 and np.isclose(selected[-1]-selected[0],w,atol=1e-8), (w,selected)


def test_section_rows_and_full_x():
    from app import compute, section_indices
    from engine import calibration
    s=Settings(step=.02,relief=1.,adaptive=False)
    x,y,ink,_,_=calibration(s)
    ids,centres=section_indices(y,True)
    assert list(ids[centres])==[round(yc/(y[1]-y[0])) for yc in (26.25,18.75,11.25,3.75)]
    # At every exact centre the raster contains printing nodes.
    for row in ids[centres]:
        assert np.any(ink[row] & (x>16))
    # Small art checks that the preview retains every X coordinate.
    image=Image.new('L',(50,25),0); b=BytesIO(); image.save(b,format='PNG')
    s=Settings(width=4,step=.05,adaptive=False)
    result=compute(vars(s),b.getvalue(),'test.png',False,'preview','stl')
    assert len(result['x'])==121
    assert all(len(p)==121 for p in result['profiles'])
    for p,runs in zip(result['profiles'],result['inkRuns']):
        for a,b in runs:
            assert np.allclose(p[a:b],result['z'])


def test_preview_mesh_matches_export():
    import struct
    from app import compute
    image=Image.new('L',(50,25),0); b=BytesIO(); image.save(b,format='PNG')
    s=Settings(width=4,step=.05,adaptive=False)
    x,y,ink,H=generate(s,b.getvalue(),'test.png')
    V,F=mesh(H,x,y)
    response=compute(vars(s),b.getvalue(),'test.png',False,'mesh','stl')
    nv,nf,w,h,z=struct.unpack_from('<IIfff',response.body)
    assert (nv,nf)==(len(V),len(F))
    assert np.isclose(z,s.base+s.relief)
    assert np.array_equal(np.frombuffer(response.body,dtype='<f4',count=3*nv,offset=20).reshape(-1,3),V)
    assert np.array_equal(np.frombuffer(response.body,dtype='<u4',offset=20+12*nv).reshape(-1,3),F)
