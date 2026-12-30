import numpy as np
import pytest
from engine import Settings, generate, mesh
from printing_calibration import Panel, font, screen, printing_calibration, PRINT_MODES


@pytest.mark.parametrize('mode',PRINT_MODES)
def test_presets_are_coplanar(mode):
    s=Settings(step=.04 if mode=='print-full' else .05,relief=1.,base=1.5,adaptive=False,mirror=False)
    x,y,ink,H=generate(s,test=mode)
    assert (x[-1],y[-1])==((96,60) if mode=='print-full' else (48,30))
    assert 0<ink.sum()<ink.size
    assert np.all(H[ink]==np.float32(2.5))
    assert np.all(H[~ink]<np.float32(2.5))
    assert not ink[0].any() and not ink[-1].any()
    assert not ink[:,0].any() and not ink[:,-1].any()


@pytest.mark.parametrize('family',['sans','serif'])
@pytest.mark.parametrize('bold',[False,True])
def test_point_sizes_use_scalable_fonts(family,bold):
    for pt in range(2,14):
        f=font(pt,family,bold)
        assert f.size==round(pt*25.4/72*100)
        assert f.getbbox('Ag')[2]>0


def test_mirror_moves_mask_and_relief_together():
    s=Settings(step=.05,relief=1.,mirror=False)
    x,y,ink,local,floor=printing_calibration(s,'print-lines')
    for frac in (.25,.5,.75,1.):
        assert np.any(np.isclose(local,frac))
        assert np.any(np.isclose(floor,2.5-frac))
    s.mirror=True
    xx,yy,ii,ll,ff=printing_calibration(s,'print-lines')
    assert np.array_equal(x,xx) and np.array_equal(y,yy)
    for a,b in ((ink,ii),(local,ll),(floor,ff)):
        assert np.array_equal(a[:,::-1],b)


@pytest.mark.parametrize('shape',['circle','square','diamond','line'])
def test_tone_endpoints_and_half_coverage(shape):
    p=Panel(np.linspace(0,48,2401),np.linspace(0,30,1501),1.,1.5)
    screen(p,2,2,46,8,shape,50,45,'steps')
    idx,_,_=p.region(2.2,3,4,7)
    assert not p.ink[idx].any()
    idx,_,_=p.region(44,3,45.8,7)
    assert p.ink[idx].all()
    screen(p,2,10,46,28,shape,50,45,'half')
    idx,_,_=p.region(3,11,45,27)
    assert .47<float(p.ink[idx].mean())<.53


def test_adaptive_press_sheet_and_mesh():
    import trimesh
    s=Settings(step=.1,relief=1.,adaptive=True,mirror=True)
    x,y,ink,H=generate(s,test='print-lines')
    assert np.all(H[ink]==np.float32(2.5))
    V,F=mesh(H,x,y)
    m=trimesh.Trimesh(V,F,process=False)
    assert m.is_watertight and m.is_winding_consistent and m.volume>0
    assert np.isclose(V[:,2].max(),2.5)
