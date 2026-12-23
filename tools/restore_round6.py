"""Restore the three old round6 models with .prepare/Scripts/python.exe tools/restore_round6.py restore."""
from pathlib import Path
import hashlib,sys,struct,zlib,json
import numpy as np
root=Path(__file__).resolve().parents[1]
base=root/'models/Irodori-TTS-v5-Small/model.safetensors'
names=['fubuki_round6_rust_bf16_merged','fubuki_round6_rust_bf16_merged_fixed','fubuki_round6_rust_merged']
def header(f):
    n=f.read(8)
    return n+f.read(int.from_bytes(n,'little'))
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').digest()
def chunks(h,rounding):
    entries=json.loads(h[8:])
    entries.pop('__metadata__')
    for key,meta in sorted(entries.items(),key=lambda kv:kv[1]['data_offsets'][0]):
        start,end=meta['data_offsets']
        ref=original[key]['data_offsets']
        b.seek(len(bh)+ref[0])
        for i in range(0,end-start,4194304):
            size=min(end-start-i,4194304)
            raw=b.read(min(size,max(0,ref[1]-ref[0]-i))).ljust(size,b'\0')
            if rounding and meta['dtype']=='F32':
                u=np.frombuffer(raw,dtype='<u4')
                raw=((u+32767+((u>>16)&1))&0xffff0000).tobytes()
            yield np.frombuffer(raw,dtype='u1')
def unpack(d,output=None):
    h=hashlib.sha256()
    with d.open('rb') as f:
        if f.read(32)!=basehash:raise ValueError('Wrong base')
        rounding=f.read(1)==b'1'
        hd=header(f);h.update(hd)
        if output:output.write(hd)
        for ref in chunks(hd,rounding):
            n=struct.unpack('<I',f.read(4))[0]
            data=ref if not n else ref^np.frombuffer(zlib.decompress(f.read(n)),dtype='u1')
            h.update(data)
            if output:output.write(data)
        if h.digest()!=f.read(32):raise ValueError('Checksum mismatch')
        return h.hexdigest()
basehash=digest(base)
with base.open('rb') as b:
 bh=header(b);original=json.loads(bh[8:])
 for name in names:
    p=root/'outputs'/name/'Irodori-TTS-v5-Small/model.safetensors'
    if p.resolve()!=p:raise ValueError(p)
    d=p.with_suffix('.irodelta')
    if sys.argv[1]=='restore':
        if p.exists():continue
        tmp=p.with_suffix('.restoring')
        with tmp.open('xb') as out:unpack(d,out)
        tmp.rename(p)
        continue
    if sys.argv[1]=='pack' and not d.exists():
        h=hashlib.sha256();rounding='bf16' in name
        with p.open('rb') as f,d.open('xb') as w:
            hd=header(f);h.update(hd);w.write(basehash+(b'1' if rounding else b'0')+hd)
            for ref in chunks(hd,rounding):
                raw=f.read(len(ref));h.update(raw)
                delta=np.frombuffer(raw,dtype='u1')^ref
                z=zlib.compress(delta,1) if delta.any() else b''
                w.write(struct.pack('<I',len(z))+z)
            if f.read(1):raise ValueError('Trailing data')
            w.write(h.digest())
    restored=unpack(d)
    if p.exists() and digest(p).hex()!=restored:raise ValueError('Original mismatch')
    print(name,d.stat().st_size,restored,flush=True)
