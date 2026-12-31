"""Build and verify the ZIP64 package."""
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED
from pathlib import Path
root=Path(__file__).resolve().parents[1]/"dist"
app=root/'KonDream-Lite'
tmp=root/(app.name+'-win64.partial')
with ZipFile(tmp,'x',allowZip64=True,compression=ZIP_DEFLATED,compresslevel=1) as z:
    for p in app.rglob('*'):
        if '.voice_cache' in p.parts or '__pycache__' in p.parts:
            continue
        if not p.is_file() or p.suffix in ('.log','.pyc','.o','.partial') or p.name in ('model.safetensors','check.txt','KonDream.error.txt','.env'):
            continue
        z.write(p,p.relative_to(root),compress_type=ZIP_STORED if p.suffix=='.png' else ZIP_DEFLATED,compresslevel=5 if p.suffix!='.png' else None)
with ZipFile(tmp) as z:
    assert z.testzip() is None
    assert app.name+'/KonDream.exe' in z.namelist()
    assert not any('.yinqi_pet_' in n or '.kondream_' in n or 'live2d联动' in n for n in z.namelist())
    print(len(z.infolist()),tmp.stat().st_size)
tmp.rename(root/(app.name+'-win64.zip'))
