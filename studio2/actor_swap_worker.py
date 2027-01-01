"""Isolated GPU face replacement worker. Uses operator-owned, licensed models only.
No auto-download; source frames are never overwritten. All output stays on G:.
"""
from __future__ import annotations
import argparse,json,math,subprocess,time
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from actor_tracking import assign


def main(spec):
    import torch  # Load CUDA libraries before ORT on Windows.
    import onnxruntime as ort
    import numpy as np
    import cv2
    from insightface.app import FaceAnalysis
    from insightface import model_zoo
    from insightface.app.common import Face
    if not torch.cuda.is_available() or 'CUDAExecutionProvider' not in ort.get_available_providers():
        raise RuntimeError('CUDA provider unavailable; do not silently fall back to CPU')
    if hasattr(ort,'preload_dlls'):ort.preload_dlls()
    root=Path(spec['models']).resolve(); pack=root/'models'/'buffalo_l'; weight=root/'inswapper_128.onnx'
    for f in [pack/'det_10g.onnx',pack/'w600k_r50.onnx',weight]:
        if not f.is_file():raise FileNotFoundError(f'Existing licensed model required: {f.name}')
    providers=['CUDAExecutionProvider','CPUExecutionProvider']
    analyser=FaceAnalysis(name='buffalo_l',root=str(root),allowed_modules=['detection','recognition'],providers=providers)
    analyser.prepare(ctx_id=0,det_size=(640,640),det_thresh=0.5)
    swapper=model_zoo.get_model(str(weight),download=False,providers=providers)
    if swapper is None:raise RuntimeError('Unable to load the selected swap model')
    sessions=[getattr(m,'session',None) for m in analyser.models.values()]+[getattr(swapper,'session',None)]
    actual=[s.get_providers() for s in sessions if s is not None]
    if not actual or any('CUDAExecutionProvider' not in x for x in actual):raise RuntimeError('Model session did not initialize CUDA')
    def faces(frame): return sorted(analyser.get(frame),key=lambda f:float((f.bbox[0]+f.bbox[2])/2))
    def embedding(f):
        v=np.asarray(f.embedding,dtype=np.float32); return v/max(float(np.linalg.norm(v)),1e-8)
    def read_image(path):
        data=np.fromfile(str(path),dtype=np.uint8); return cv2.imdecode(data,cv2.IMREAD_COLOR)
    def reference(path):
        path=Path(path); samps=[]
        if path.suffix.lower() in ('.jpg','.jpeg','.png','.webp'):
            img=read_image(path)
            if img is not None:samps=[img]
        else:
            cap=cv2.VideoCapture(str(path)); n=int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            for idx in np.linspace(0,max(n-1,0),min(8,max(n,1)),dtype=int):
                cap.set(cv2.CAP_PROP_POS_FRAMES,int(idx));ok,img=cap.read()
                if ok:samps.append(img)
            cap.release()
        embs=[]; first=None
        for img in samps:
            pad=max(16,round(min(img.shape[:2])*.20))
            padded=cv2.copyMakeBorder(img,pad,pad,pad,pad,cv2.BORDER_CONSTANT,value=(128,128,128))
            ls=analyser.get(padded)
            if len(ls)!=1:continue  # require an unambiguous reference, not largest stranger
            f=ls[0]; e=embedding(f)
            if first is None:first=e
            if float(e@first)>=.45:embs.append(e)
        if not embs:raise ValueError('Reference must contain one clear face')
        return Face(embedding=np.mean(embs,axis=0))
    source=Path(spec['video']); out=Path(spec['out']); out.mkdir(parents=True,exist_ok=True)
    cap=cv2.VideoCapture(str(source));fps=float(cap.get(cv2.CAP_PROP_FPS)); frames=int(cap.get(cv2.CAP_PROP_FRAME_COUNT));w=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH));h=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if not cap.isOpened() or not 0<fps<=120 or not 0<w<=3840 or not 0<h<=2160 or not 0<frames<=7200:raise ValueError('Unsupported video: up to 4K and 7200 frames')
    if w%2 or h%2:raise ValueError('Video width and height must be even')
    frame_index=round(float(spec.get('anchor_seconds',0))*fps)
    if not 0<=frame_index<frames:raise ValueError('Anchor time outside video')
    cap.set(cv2.CAP_PROP_POS_FRAMES,frame_index); ok,frame=cap.read()
    if not ok:raise RuntimeError('Cannot decode anchor frame')
    anchor_faces=faces(frame); anchor_emb=[embedding(f) for f in anchor_faces]
    preview=frame.copy()
    for k,f in enumerate(anchor_faces):
        x1,y1,x2,y2=map(int,f.bbox);cv2.rectangle(preview,(x1,y1),(x2,y2),(0,210,255),2);cv2.putText(preview,str(k+1),(x1,max(18,y1-7)),cv2.FONT_HERSHEY_SIMPLEX,.75,(0,210,255),2)
    cv2.imencode('.jpg',preview)[1].tofile(str(out/'actors.jpg'))
    if spec['action']=='scan':
        cap.release(); return {'faces':len(anchor_faces),'frames':frames,'fps':fps,'width':w,'height':h,'providers':actual}
    mapping={int(m['actor'])-1:reference(m['reference']) for m in spec['mapping']}
    if not mapping or min(mapping)<0 or max(mapping)>=len(anchor_faces):raise ValueError('Choose visible actor numbers from the preview')
    # Keep the origin timestamp and geometry; CFR videos preserve frame cadence. VFR is reported by caller.
    cap.set(cv2.CAP_PROP_POS_FRAMES,0); temp=out/'swap_video_only.mp4'; final=out/'actor_swap.mp4'
    ff=spec['ffmpeg'];cmd=[ff,'-hide_banner','-loglevel','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s',f'{w}x{h}','-r',f'{fps:.9f}','-i','pipe:0','-an','-c:v','libx264','-preset','fast','-crf','17','-pix_fmt','yuv420p',str(temp)]
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE)
    counts={str(k+1):0 for k in mapping};n=0;t=time.monotonic();unmatched=0
    try:
        while True:
            ok,frame=cap.read()
            if not ok:break
            detected=faces(frame); vectors=[embedding(f) for f in detected]
            slots=assign([[float(x@y) for y in vectors] for x in anchor_emb])
            result=frame.copy();active=0
            for k,source_face in mapping.items():
                j=slots.get(k)
                if j is None:continue
                result=swapper.get(result,detected[j],source_face,paste_back=True);counts[str(k+1)]+=1;active+=1
            unmatched+=len(mapping)-active
            proc.stdin.write(result.tobytes());n+=1
            if n%24==0:print(json.dumps({'processed':n,'total':frames}),flush=True)
    finally:
        cap.release();proc.stdin.close();rc=proc.wait()
    if rc or n==0 or not all(counts.values()):raise RuntimeError('Video encoding failed or an actor was never confidently matched')
    # Preserve original audio, or use explicitly supplied authorized dialogue. Add persistent synthetic marker.
    audio=spec.get('audio'); command=[ff,'-hide_banner','-loglevel','error','-y','-i',str(temp),'-i',str(audio or source),'-map','0:v:0','-map','1:a:0?','-vf',"drawtext=fontfile='C\\:/Windows/Fonts/arial.ttf':text='SYNTHETIC ACTOR':fontsize=18:fontcolor=white:box=1:boxcolor=black@0.50:boxborderw=5:x=w-tw-12:y=12",'-c:v','libx264','-crf','17','-preset','fast','-c:a','aac','-b:a','192k','-movflags','+faststart','-t',str(n/fps),str(final)]
    subprocess.run(command,check=True)
    return {'frames':n,'fps':fps,'width':w,'height':h,'matched_frames':counts,'unmatched_slots':unmatched,'coverage':{k:round(v/n,4) for k,v in counts.items()},'elapsed_seconds':round(time.monotonic()-t,2),'providers':actual,'final':final.name,'audio_replaced':bool(audio),'lip_sync':False}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('spec');args=parser.parse_args();p=Path(args.spec)
    spec=json.loads(p.read_text(encoding='utf-8-sig'))
    result=main(spec); (Path(spec['out'])/'worker_result.json').write_text(json.dumps(result,indent=2),encoding='utf-8'); print(json.dumps(result),flush=True)
