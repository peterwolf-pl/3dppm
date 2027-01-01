"""Local web application for 3DPPM. Run: python app.py"""
from pathlib import Path
from io import BytesIO
import base64, json, tempfile, struct, zipfile, shutil, time, uuid, re, logging
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, FileResponse, Response
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from PIL import Image
import numpy as np
from engine import Settings, generate, mesh, write_stl, write_3mf
from printing_calibration import PRINT_MODES
import cmyk
from emboss import EmbossSettings, generate_pair
import type_tiles
from local_fonts import public_fonts

ROOT=Path(__file__).parent
app=FastAPI(title='3DPPM')
DOWNLOADS=tempfile.TemporaryDirectory(prefix='3dppm-downloads-')
DOWNLOAD_TTL=3600
log=logging.getLogger('uvicorn.error')

@app.get('/',response_class=HTMLResponse)
def home():
    return (ROOT/'index.html').read_text(encoding='utf-8')


@app.get('/emboss',response_class=HTMLResponse)
def emboss_home():
    return (ROOT/'emboss.html').read_text(encoding='utf-8')


@app.get('/type-tiles',response_class=HTMLResponse)
def type_tiles_home():
    return (ROOT/'type_tiles.html').read_text(encoding='utf-8')


@app.get('/type-tiles/fonts')
async def type_tiles_fonts(refresh:bool=False):
    return {'fonts':await run_in_threadpool(public_fonts,refresh)}


@app.get('/type-tiles/download/{token}')
def type_tiles_download(token:str):
    return archive_response(token,'3DPPM-type-tiles.zip')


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


def compute(opts,data,name,calibration,action,fmt,prepared=None,output_name=None):
    s=Settings(**opts)
    x,y,ink,H=prepared if prepared is not None else generate(s,data,name,calibration)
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
    return FileResponse(path,filename=(output_name or ('3DPPM-'+calibration if isinstance(calibration,str) else '3DPPM-calibration' if calibration else '3DPPM-plate'))+suffix,media_type='application/octet-stream',background=BackgroundTask(path.unlink,missing_ok=True))

def publish_archive(response, filename='3DPPM-CMYK.zip', route='/download/'):
    """Offer a normal browser download without buffering the archive in JS."""
    folder=Path(DOWNLOADS.name)
    now=time.time()
    for old in folder.glob('*.zip'):
        try:
            if now-old.stat().st_mtime>DOWNLOAD_TTL: old.unlink(missing_ok=True)
        except OSError:
            pass
    token=uuid.uuid4().hex
    source=Path(response.path)
    target=folder/(token+'.zip')
    try:
        shutil.move(str(source),str(target))
        target.touch()
    except BaseException:
        source.unlink(missing_ok=True)
        target.unlink(missing_ok=True)
        raise
    return {'download':route+token,'filename':filename,'bytes':target.stat().st_size}


@app.get('/download/{token}')
def download_archive(token:str):
    return archive_response(token,'3DPPM-CMYK.zip')


@app.get('/emboss/download/{token}')
def emboss_download(token:str):
    return archive_response(token,'3DPPM-emboss.zip')


def archive_response(token,filename):
    if not re.fullmatch(r'[0-9a-f]{32}',token):
        raise HTTPException(404,'Nieprawidłowy identyfikator archiwum.')
    path=Path(DOWNLOADS.name)/(token+'.zip')
    if not path.is_file() or time.time()-path.stat().st_mtime>DOWNLOAD_TTL:
        raise HTTPException(404,'Archiwum wygasło. Wygeneruj je ponownie.')
    return FileResponse(path,filename=filename,media_type='application/zip',
                        headers={'Cache-Control':'no-store'})


def compute_cmyk(opts,data,name,action,fmt,options,profile):
    s=Settings(**opts)
    x,y,plates,info=cmyk.masks(s,data,name,options,profile)
    channel=options.get('channel','K')
    if channel not in cmyk.CHANNELS or len(channel)!=1:
        raise ValueError('Nieznana separacja.')
    if action in ('export-all','export-all-download'):
        suffix='.3mf' if fmt=='3mf' else '.stl'
        with tempfile.NamedTemporaryFile(suffix='.zip',delete=False) as t:
            path=Path(t.name)
        try:
            with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as archive:
                manifest=dict(info,width_mm=float(x[-1]),height_mm=float(y[-1]),
                    nominal_print_z_mm=s.base+s.relief,base_mm=s.base,geometry=opts,channels={})
                for ch,ink in plates.items():
                    log.info('CMYK export: generating %s (%d grid nodes)',ch,ink.size)
                    try:
                        H=cmyk.channel_heights(s,x,y,ink)
                        V,F=mesh(H,x,y)
                    except Exception as e:
                        raise ValueError(f'Separacja {ch}: {e}') from e
                    plate=Path(tmp)/('3DPPM-'+ch+suffix)
                    (write_3mf if fmt=='3mf' else write_stl)(plate,V,F)
                    archive.write(plate,plate.name,compress_type=zipfile.ZIP_STORED if fmt=='3mf' else zipfile.ZIP_DEFLATED)
                    plate.unlink()
                    manifest['channels'][ch]={'ink_nodes':int(ink.sum()),'blank':not bool(ink.any())}
                    del H,V,F
                archive.writestr('manifest.json',json.dumps(manifest,indent=2,ensure_ascii=False))
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        response=FileResponse(path,filename='3DPPM-CMYK.zip',media_type='application/zip',
                            background=BackgroundTask(path.unlink,missing_ok=True))
        return publish_archive(response) if action=='export-all-download' else response
    ink=plates[channel]
    H=cmyk.channel_heights(s,x,y,ink)
    result=compute(opts,data,name,False,action,fmt,(x,y,ink,H),'3DPPM-'+channel)
    if action=='preview':
        result['cmyk']=dict(info,channel=channel,blank=not bool(ink.any()),
            masks={ch:img64(np.where(mask,0,255).astype('uint8')) for ch,mask in plates.items()},
            composite=img64(cmyk.composite(plates)))
    return result


def compute_emboss(opts,data,name,action,fmt,part):
    s=EmbossSettings(**opts)
    x,y,pair=generate_pair(data,name,s)
    info=pair['info']
    if part not in ('female','male'):
        raise ValueError('Nieznana część zestawu.')
    if action=='preview':
        # Section coordinates are always in assembly orientation, not print orientation.
        ids=np.unique(np.r_[np.linspace(0,len(y)-1,min(100,len(y))).astype(int),
                            np.unravel_index(np.argmax(pair['depth']),pair['depth'].shape)[0]])
        best=int(np.searchsorted(ids,np.unravel_index(np.argmax(pair['depth']),pair['depth'].shape)[0]))
        return dict(info,mask=img64(np.where(pair['ink'],0,255).astype('uint8')),
            female=img64(np.round(255*pair['depth']/s.depth).astype('uint8')),
            male=img64(np.round(255*(1-pair['counter']/s.depth)).astype('uint8')),
            x=x.round(7).tolist(),y=y[ids].round(7).tolist(),best=best,
            femaleProfiles=pair['depth'][ids].round(6).tolist(),
            maleProfiles=pair['counter'][ids].round(6).tolist())
    if action=='mesh':
        V,F=mesh(pair[part],x,y)
        return Response(struct.pack('<IIfff',len(V),len(F),float(x[-1]),float(y[-1]),float(V[:,2].max()))
            +V.astype('<f4',copy=False).tobytes()+F.astype('<u4',copy=False).tobytes(),
            media_type='application/octet-stream')
    suffix='.3mf' if fmt=='3mf' else '.stl'
    writer=write_3mf if fmt=='3mf' else write_stl
    if action=='export-pair':
        with tempfile.NamedTemporaryFile(suffix='.zip',delete=False) as t:
            path=Path(t.name)
        try:
            with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as archive:
                for key in ('female','male'):
                    V,F=mesh(pair[key],x,y)
                    target=Path(tmp)/('3DPPM-'+key+suffix)
                    writer(target,V,F)
                    archive.write(target,target.name,compress_type=zipfile.ZIP_STORED if fmt=='3mf' else zipfile.ZIP_DEFLATED)
                    target.unlink()
                    del V,F
                archive.writestr('manifest.json',json.dumps(dict(info,settings=opts,assembly='Flip upper tool about Y to face lower tool; align XY edges; start with nominal land clearance.'),indent=2))
                archive.writestr('README.txt','Trial tooling only. Test paper and resin at low force; inspect for cracks. No press-force rating.\n')
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return publish_archive(FileResponse(path),filename='3DPPM-emboss.zip',route='/emboss/download/')
    V,F=mesh(pair[part],x,y)
    with tempfile.NamedTemporaryFile(suffix=suffix,delete=False) as t:
        path=Path(t.name)
    try:
        writer(path,V,F)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return FileResponse(path,filename='3DPPM-'+part+suffix,media_type='application/octet-stream',
                        background=BackgroundTask(path.unlink,missing_ok=True))


@app.post('/emboss/generate')
async def emboss_endpoint(request:Request):
    try:
        f=await request.form()
        opts=json.loads(f['settings'])
        action=f.get('action','preview'); fmt=f.get('format','stl'); part=f.get('part','female')
        if action not in ('preview','mesh','export','export-pair') or fmt not in ('stl','3mf'):
            raise ValueError('Nieznana operacja.')
        upload=f.get('file')
        if not upload or not getattr(upload,'filename',None): raise ValueError('Wybierz grafikę.')
        data=await upload.read(30*1024*1024+1)
        if len(data)>30*1024*1024: raise ValueError('Limit pliku wejściowego: 30 MB.')
        return await run_in_threadpool(compute_emboss,opts,data,upload.filename,action,fmt,part)
    except Exception as e:
        log.exception('3DPPM emboss generation failed')
        raise HTTPException(400,str(e) or type(e).__name__) from e


def compute_type_tiles(opts,font_data,action,fmt,selected):
    s=type_tiles.TypeSettings(**opts)
    font,records,info=type_tiles.layout(s,font_data)
    record=next((r for r in records if r['code']==selected),records[0])
    suffix='.3mf' if fmt=='3mf' else '.stl'
    writer=write_3mf if fmt=='3mf' else write_stl
    if action=='export-set':
        with tempfile.NamedTemporaryFile(suffix='.zip',delete=False) as t:
            path=Path(t.name)
        try:
            with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as archive:
                manifest=dict(info,settings=opts,glyphs=[])
                for rec in records:
                    log.info('Type tiles: %s (%dx%d)',rec['code'],rec['cols'],rec['rows'])
                    V,F=type_tiles.tile_mesh(s,font,rec)
                    target=Path(tmp)/(type_tiles.filename(rec)+suffix)
                    writer(target,V,F)
                    archive.write(target,target.name,compress_type=zipfile.ZIP_STORED if fmt=='3mf' else zipfile.ZIP_DEFLATED)
                    manifest['glyphs'].append(dict(rec,file=target.name))
                    target.unlink()
                    del V,F
                archive.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False,indent=2))
                archive.writestr('README.txt','One file per distinct character. See manifest for required quantities. Test socket fit and printing height before production.\n')
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return publish_archive(FileResponse(path),filename='3DPPM-type-tiles.zip',route='/type-tiles/download/')
    x,y,ink,H,bottom=type_tiles.tile(s,font,record)
    if action=='preview':
        gray=np.round(255*(1-np.clip((H-s.body)/s.relief,0,1))).astype('uint8')
        socket=np.round(255*(1-bottom/max(s.socket_depth,.01))).astype('uint8')
        return dict(info,glyphs=records,selected=record['code'],
            mask=img64(np.where(ink,0,255).astype('uint8')),heightMap=img64(gray),socketMap=img64(socket),
            blank=not bool(ink.any()),inkNodes=int(ink.sum()))
    V,F=mesh(H,x,y,bottom=bottom if s.mounting!='flat' else None)
    if action=='mesh':
        return Response(struct.pack('<IIfff',len(V),len(F),float(x[-1]),float(y[-1]),float(V[:,2].max()))
            +V.astype('<f4',copy=False).tobytes()+F.astype('<u4',copy=False).tobytes(),
            media_type='application/octet-stream')
    with tempfile.NamedTemporaryFile(suffix=suffix,delete=False) as t:
        path=Path(t.name)
    try:
        writer(path,V,F)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return FileResponse(path,filename=type_tiles.filename(record)+suffix,media_type='application/octet-stream',
                        background=BackgroundTask(path.unlink,missing_ok=True))


@app.post('/type-tiles/generate')
async def type_tiles_endpoint(request:Request):
    try:
        f=await request.form()
        opts=json.loads(f['settings'])
        action=f.get('action','preview'); fmt=f.get('format','stl'); selected=f.get('selected','')
        if action not in ('preview','mesh','export','export-set') or fmt not in ('stl','3mf'):
            raise ValueError('Nieznana operacja.')
        font_data=None
        upload=f.get('font')
        if upload and getattr(upload,'filename',None):
            if Path(upload.filename).suffix.lower() not in ('.ttf','.otf'):
                raise ValueError('Wybierz font TTF lub OTF.')
            font_data=await upload.read(20*1024*1024+1)
            if len(font_data)>20*1024*1024: raise ValueError('Limit fontu: 20 MB.')
        return await run_in_threadpool(compute_type_tiles,opts,font_data,action,fmt,selected)
    except Exception as e:
        log.exception('3DPPM type tile generation failed')
        raise HTTPException(400,str(e) or type(e).__name__) from e


@app.post('/generate')
async def endpoint(request:Request):
    try:
        f=await request.form(); opts=json.loads(f['settings']); mode=f.get('mode','art'); cal=mode if mode in PRINT_MODES else mode=='calibration'; action=f.get('action','preview'); fmt=f.get('format','stl')
        if mode not in ('art','cmyk','calibration',*PRINT_MODES): raise ValueError('Nieznany tryb.')
        if action not in ('preview','export','mesh','export-all','export-all-download') or (action in ('export-all','export-all-download') and mode!='cmyk') or fmt not in ('stl','3mf'): raise ValueError('Nieznana operacja.')
        data=None; name=''
        if not cal:
            upload=f.get('file')
            if not upload or not getattr(upload,'filename',None): raise ValueError('Wybierz grafikę.')
            data=await upload.read(30*1024*1024+1); name=upload.filename
            if len(data)>30*1024*1024: raise ValueError('Limit pliku wejściowego: 30 MB.')
        if mode=='cmyk':
            options=json.loads(f.get('cmyk','{}'))
            profile=None
            icc=f.get('icc')
            if icc and getattr(icc,'filename',None):
                profile=await icc.read(8*1024*1024+1)
                if len(profile)>8*1024*1024: raise ValueError('Limit profilu ICC: 8 MB.')
            return await run_in_threadpool(compute_cmyk,opts,data,name,action,fmt,options,profile)
        return await run_in_threadpool(compute,opts,data,name,cal,action,fmt)
    except Exception as e:
        log.exception('3DPPM generation failed')
        raise HTTPException(400,str(e) or type(e).__name__) from e

if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=8765)
