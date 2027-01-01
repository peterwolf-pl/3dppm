"""Regression tests for local font discovery and generation."""
import json
from pathlib import Path
import pytest
from PIL import ImageFont
import local_fonts
from printing_calibration import font
from type_tiles import TypeSettings, get_font, layout

@pytest.fixture
def local_catalog(monkeypatch):
    paths=[Path(font(12,'sans',False).path),Path(font(12,'serif',True).path)]
    monkeypatch.setattr(local_fonts,'font_paths',lambda:paths)
    monkeypatch.setattr(local_fonts,'_catalog',None)
    return local_fonts.public_fonts(refresh=True)

def test_catalogue_and_selected_face(local_catalog):
    assert len(local_catalog)==2
    assert all(len(e['id'])==32 and 'path' not in e for e in local_catalog)
    entry=next(e for e in local_catalog if e['family']==font(12,'sans',False).getname()[0])
    s=TypeSettings(text='Ag',pt=18,local_font_id=entry['id'])
    face,records,info=layout(s)
    assert face.getname()==(entry['family'],entry['style'])
    assert face.size==round(18*25.4/72*100)
    assert info['font']==' / '.join(face.getname())
    assert len(records)==2
    with pytest.raises(ValueError): get_font(s,b'other font')
    s.local_font_id='0'*32
    with pytest.raises(ValueError,match='niedostępny'): get_font(s)

def test_font_collection_header(tmp_path):
    p=tmp_path/'collection.ttc'
    p.write_bytes(b'ttcf'+bytes([0,1,0,0])+bytes([0,0,0,3]))
    assert local_fonts.face_count(p)==3
    q=tmp_path/'single.ttf';q.write_bytes(b'fake')
    assert local_fonts.face_count(q)==1

def test_local_font_api_and_generation(local_catalog):
    from fastapi.testclient import TestClient
    from app import app
    c=TestClient(app)
    r=c.get('/type-tiles/fonts?refresh=true')
    assert r.status_code==200
    entries=r.json()['fonts']
    assert entries==local_catalog
    entry=entries[-1]
    s=TypeSettings(text='A',pt=12,step=.1,adaptive=False,local_font_id=entry['id'])
    form={'settings':json.dumps(vars(s)),'action':'preview','format':'stl'}
    r=c.post('/type-tiles/generate',data=form)
    assert r.status_code==200,r.text
    assert r.json()['font']==entry['family']+' / '+entry['style']
    form['action']='mesh'
    assert c.post('/type-tiles/generate',data=form).status_code==200
    form['action']='export'
    r=c.post('/type-tiles/generate',data=form)
    assert r.status_code==200 and len(r.content)>84
    s.local_font_id='/etc/passwd'
    form['settings']=json.dumps(vars(s))
    assert c.post('/type-tiles/generate',data=form).status_code==400
