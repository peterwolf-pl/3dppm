"""Local web application for 3DPPM. Run: python app.py"""
from pathlib import Path
from io import BytesIO
import base64, json, tempfile, struct
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, FileResponse, Response
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from PIL import Image
import numpy as np
from engine import Settings, generate, mesh, write_stl, write_3mf
from printing_calibration import PRINT_MODES

ROOT=Path(__file__).parent
app=FastAPI(title='3DPPM')

@app.get('/',response_class=HTMLResponse)
def home():
    return (ROOT/'index.html').read_text(encoding='utf-8')


@app.get('/viewer.js')
def viewer_script():
    return FileResponse(ROOT/'viewer.js',media_type='application/javascript')


def img64(a):
    im=Image.fromarray(a[::-1]); im.thumbnail((1200,850)); buf=BytesIO(); im.save(buf,format='PNG'); return 'data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode()


def section_indices(y, calibration):
    """Include actual grid rows through the calibration dot centres."""
    ids=np.linspace(0,len(y)-1,min(80,len(y))).astype(int)
    centres=[int(round(yc/(y[1]-y[0]))) for yc in (26.25,18.75,11.25,3.75)] if calibration is True else []
    ids=np.unique(np.r_[ids,np.asarray(centres,dtype=int)])
    centre_ids=[int(np.searchsorted(ids,c)) for c in centres]
    return ids,centre_ids


def compute(opts,data,name,calibration,action,fmt):
    s=Settings(**opts); x,y,ink,H=generate(s,data,name,calibration)
    z=s.base+s.relief
    if action=='preview':
        gray=np.round(255*(1-np.clip((H-s.base)/s.relief,0,1))).astype('uint8')
        # Never decimate X: a narrow ink plateau can disappear between samples.
        ids,centre_ids=section_indices(y,calibration)
        # Check whether each ink node is part of at least one fully ink triangle on the grid.
        a,b,c,d=ink[:-1,:-1],ink[:-1,1:],ink[1:,:-1],ink[1:,1:]
        f1=a&b&c; f2=b&c&d
        covered=np.zeros_like(ink); covered[:-1,:-1]|=f1; covered[:-1,1:]|=f1|f2; covered[1:,:-1]|=f1|f2; covered[1:,1:]|=f2
        missing=int(np.count_nonzero(ink&~covered))
        near=int(np.count_nonzero((~ink)&(z-H<.10)))
        return {'mask':img64(np.where(ink,0,255).astype('uint8')),'depth':img64(gray),
          'width':float(x[-1]),'height':float(y[-1]),'z':z,'stepX':float(x[1]-x[0]),'stepY':float(y[1]-y[0]),
          'inkNodes':int(ink.sum()),'uncoveredNodes':missing,'nearNodes':near,'nodes':int(ink.size),
          'x':x.round(8).tolist(),'y':y[ids].round(8).tolist(),
          'profiles':H[ids].round(6).tolist(),'centreRows':centre_ids,
          'inkRuns':[np.flatnonzero(np.diff(np.r_[False,ink[i],False])).reshape(-1,2).tolist() for i in ids]}
    V,F=mesh(H,x,y)
    if action=='mesh':
        # Same indexed geometry as STL/3MF; little-endian binary, no JSON expansion.
        header=struct.pack('<IIfff',len(V),len(F),float(x[-1]),float(y[-1]),z)
        return Response(header+V.astype('<f4',copy=False).tobytes()+F.astype('<u4',copy=False).tobytes(),media_type='application/octet-stream')
    suffix='.3mf' if fmt=='3mf' else '.stl'
    with tempfile.NamedTemporaryFile(suffix=suffix,delete=False) as t: path=Path(t.name)
    try:
        (write_3mf if fmt=='3mf' else write_stl)(path,V,F)
    except BaseException:
        path.unlink(missing_ok=True); raise
    return FileResponse(path,filename=('3DPPM-'+calibration if isinstance(calibration,str) else '3DPPM-calibration' if calibration else '3DPPM-plate')+suffix,media_type='application/octet-stream',background=BackgroundTask(path.unlink,missing_ok=True))

@app.post('/generate')
async def endpoint(request:Request):
    try:
        f=await request.form(); opts=json.loads(f['settings']); mode=f.get('mode','art'); cal=mode if mode in PRINT_MODES else mode=='calibration'; action=f.get('action','preview'); fmt=f.get('format','stl')
        if mode not in ('art','calibration',*PRINT_MODES): raise ValueError('Nieznany tryb.')
        if action not in ('preview','export','mesh') or fmt not in ('stl','3mf'): raise ValueError('Nieznana operacja.')
        data=None; name=''
        if not cal:
            upload=f.get('file')
            if not upload or not getattr(upload,'filename',None): raise ValueError('Wybierz grafikę.')
            data=await upload.read(30*1024*1024+1); name=upload.filename
            if len(data)>30*1024*1024: raise ValueError('Limit pliku wejściowego: 30 MB.')
        return await run_in_threadpool(compute,opts,data,name,cal,action,fmt)
    except Exception as e:
        raise HTTPException(400,str(e)) from e

if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=8765)
