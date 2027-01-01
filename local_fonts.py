"""Local scalable font catalogue; clients select opaque face IDs, never paths."""
from pathlib import Path
from functools import lru_cache
import ctypes
import ctypes.util
import hashlib
import os
import struct
import subprocess
import sys
import threading
from PIL import ImageFont

EXTENSIONS={'.ttf','.otf','.ttc','.otc','.dfont'}
_lock=threading.RLock()
_catalog=None

def roots():
    home=Path.home()
    if sys.platform=='darwin':
        return [home/'Library/Fonts',Path('/Library/Fonts'),Path('/System/Library/Fonts'),
                Path('/Network/Library/Fonts')]
    if sys.platform=='win32':
        return [Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts',
                Path(os.environ.get('LOCALAPPDATA',str(home)))/'Microsoft/Windows/Fonts']
    return [home/'.fonts',Path(os.environ.get('XDG_DATA_HOME',str(home/'.local/share')))/'fonts',
            Path('/usr/share/fonts'),Path('/usr/local/share/fonts')]

def mac_font_urls():
    """CoreText exposes registered/activated fonts, including fonts outside standard folders."""
    if sys.platform!='darwin': return []
    try:
        cf=ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
        ct=ctypes.CDLL('/System/Library/Frameworks/CoreText.framework/CoreText')
        ct.CTFontManagerCopyAvailableFontURLs.argtypes=[]
        ct.CTFontManagerCopyAvailableFontURLs.restype=ctypes.c_void_p
        cf.CFArrayGetCount.argtypes=[ctypes.c_void_p]
        cf.CFArrayGetCount.restype=ctypes.c_long
        cf.CFArrayGetValueAtIndex.argtypes=[ctypes.c_void_p,ctypes.c_long]
        cf.CFArrayGetValueAtIndex.restype=ctypes.c_void_p
        cf.CFURLGetFileSystemRepresentation.argtypes=[ctypes.c_void_p,ctypes.c_ubyte,ctypes.c_void_p,ctypes.c_long]
        cf.CFURLGetFileSystemRepresentation.restype=ctypes.c_ubyte
        cf.CFRelease.argtypes=[ctypes.c_void_p]
        cf.CFRelease.restype=None
        arr=ct.CTFontManagerCopyAvailableFontURLs()
        if not arr: return []
        paths=[]
        try:
            for i in range(cf.CFArrayGetCount(arr)):
                buf=ctypes.create_string_buffer(16384)
                url=cf.CFArrayGetValueAtIndex(arr,i)
                if url and cf.CFURLGetFileSystemRepresentation(url,1,buf,len(buf)):
                    paths.append(Path(os.fsdecode(buf.value)))
        finally:
            cf.CFRelease(arr)
        return paths
    except (OSError,AttributeError):
        return []

def font_paths():
    paths=set(mac_font_urls())
    for root in roots():
        try:
            for folder,_,files in os.walk(root,followlinks=False):
                for name in files:
                    p=Path(folder)/name
                    if p.suffix.lower() in EXTENSIONS: paths.add(p)
        except OSError:
            continue
    if sys.platform.startswith('linux'):
        try:
            result=subprocess.run(['fc-list','--format','%{file}\\n'],capture_output=True,
                                  text=True,timeout=10,check=True)
            paths.update(Path(p) for p in result.stdout.splitlines() if p)
        except (OSError,subprocess.SubprocessError):
            pass
    resolved=set()
    for path in paths:
        try:
            p=path.resolve(strict=True)
            if p.is_file() and p.suffix.lower() in EXTENSIONS: resolved.add(p)
        except (OSError,RuntimeError):
            pass
    return sorted(resolved,key=str)

def face_count(path):
    try:
        with path.open('rb') as f: header=f.read(12)
        if header[:4]==b'ttcf' and len(header)==12:
            return min(512,max(1,struct.unpack('>I',header[8:12])[0]))
    except OSError:
        return 0
    # Resource-fork suitcase: probe until FreeType rejects an index.
    return 256 if path.suffix.lower()=='.dfont' else 1

def scan():
    found={}
    for path in font_paths():
        for index in range(face_count(path)):
            try:
                face=ImageFont.truetype(str(path),64,index=index)
                # Bitmap-only fonts often reject arbitrary sizes; require scalable rendering.
                ImageFont.truetype(str(path),117,index=index)
                family,style=face.getname()
                family=str(family or path.stem)
                style=str(style or 'Regular')
                if not face.getbbox('A'): continue
            except (OSError,ValueError,TypeError):
                if path.suffix.lower()=='.dfont': break
                continue
            fid=hashlib.sha256(os.fsencode(str(path))+b'\0'+str(index).encode()).hexdigest()[:32]
            found[fid]={'id':fid,'family':family,'style':style,'file':path.name,'index':index,'path':path}
    return found

def catalogue(refresh=False):
    global _catalog
    with _lock:
        if _catalog is None or refresh: _catalog=scan()
        return _catalog

def public_fonts(refresh=False):
    entries=catalogue(refresh).values()
    return sorted(({k:v for k,v in e.items() if k!='path'} for e in entries),
                  key=lambda e:(e['family'].casefold(),e['style'].casefold(),e['file'].casefold(),e['index']))

def load_face(fid,size):
    if not isinstance(fid,str) or len(fid)!=32:
        raise ValueError('Nieprawidłowy identyfikator fontu lokalnego.')
    entry=catalogue().get(fid)
    if entry is None:
        raise ValueError('Wybrany font nie jest już dostępny. Odśwież listę i wybierz font ponownie.')
    try:
        return ImageFont.truetype(str(entry['path']),size,index=entry['index'])
    except (OSError,ValueError) as e:
        raise ValueError('Nie można otworzyć wybranej odmiany fontu lokalnego. Odśwież listę.') from e
