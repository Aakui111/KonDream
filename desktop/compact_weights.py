"""Stream FP32 parameters to BF16 with ties-to-even rounding; retain non-floating buffers."""
import json,sys
from pathlib import Path
import numpy as np
def convert(src,dst):
    with src.open('rb') as f:
        header=json.loads(f.read(int.from_bytes(f.read(8),'little')))
        offset=0
        jobs=[]
        for key,item in sorted(((k,v) for k,v in header.items() if k!='__metadata__'),key=lambda kv:kv[1]['data_offsets'][0]):
            a,b=item['data_offsets']
            halve=item['dtype']=='F32'
            jobs.append((b-a,halve))
            if halve:item['dtype']='BF16'
            end=offset+(b-a)//(2 if halve else 1)
            item['data_offsets']=[offset,end]
            offset=end
        raw=json.dumps(header,ensure_ascii=False,separators=(',',':')).encode()
        raw+=b' '*(-len(raw)%8)
        dst.parent.mkdir(parents=True,exist_ok=True)
        tmp=dst.with_suffix('.partial')
        with tmp.open('wb') as w:
            w.write(len(raw).to_bytes(8,'little'));w.write(raw)
            for size,halve in jobs:
                while size:
                    n=min(size,8*1024**2)
                    data=f.read(n)
                    assert len(data)==n
                    if halve:
                        x=np.frombuffer(data,dtype='<u4')
                        assert not np.any((x&0x7f800000)==0x7f800000)
                        data=((x+32767+((x>>16)&1))>>16).astype('<u2')
                    w.write(data)
                    size-=n
            assert not f.read(1) and w.tell()==8+len(raw)+offset
        tmp.replace(dst)


def export_compact(src, output):
    convert(src, output / "compact.safetensors")
    with src.open("rb") as f:
        n = f.read(8)
        (output / "header.bin").write_bytes(n + f.read(int.from_bytes(n, "little")))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model',default='outputs/fubuki_rust_lora_3000_merged/Irodori-TTS-v5-Small/model.safetensors')
    parser.add_argument('--out-dir',default=None)
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    model_path=Path(args.model)
    src=model_path if model_path.is_absolute() else (root/model_path)
    if args.out_dir:
        output=Path(args.out_dir)
    elif not model_path.is_absolute():
        output=(root/'dist/KonDream-Lite/app'/model_path).parent
    else:
        output=src.parent
    export_compact(src, output)
