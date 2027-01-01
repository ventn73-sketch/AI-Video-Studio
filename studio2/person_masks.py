"""Local person segmentation for synthetic single-actor SCAIL/WAN benchmarks.
U2Net human segmentation, matching rembg's published ONNX normalization; no downloads.
"""
from __future__ import annotations
import json,subprocess,sys
from pathlib import Path

def main(spec):
    import torch,onnxruntime as ort,cv2,numpy as np
    if hasattr(ort,'preload_dlls'):ort.preload_dlls()
    session=ort.InferenceSession(spec['model'],providers=['CUDAExecutionProvider','CPUExecutionProvider'])
    if 'CUDAExecutionProvider' not in session.get_providers():raise RuntimeError('CUDA segmentation unavailable')
    name=session.get_inputs()[0].name
    def segment(img):
        rgb=cv2.resize(cv2.cvtColor(img,cv2.COLOR_BGR2RGB),(320,320),interpolation=cv2.INTER_AREA).astype(np.float32)
        rgb/=max(float(rgb.max()),1.0)
        x=((rgb-np.array([.485,.456,.406],np.float32))/np.array([.229,.224,.225],np.float32)).transpose(2,0,1)[None]
        pred=session.run(None,{name:x})[0].squeeze()
        pred=(pred-pred.min())/max(float(pred.max()-pred.min()),1e-6)
        mask=cv2.resize(pred,(img.shape[1],img.shape[0]),interpolation=cv2.INTER_LINEAR)
        mask=(mask>.50).astype(np.uint8)*255
        count,labels,stats,_=cv2.connectedComponentsWithStats(mask)
        if count<2:raise ValueError('No person confidently detected')
        idx=1+int(np.argmax(stats[1:,cv2.CC_STAT_AREA]));area=stats[idx,cv2.CC_STAT_AREA]/mask.size
        if not .02<area<.85:raise ValueError('Unreliable human segmentation area')
        return (labels==idx).astype(np.uint8)*255
    out=Path(spec['out']);out.mkdir(parents=True,exist_ok=True)
    ref=cv2.imdecode(np.fromfile(spec['reference'],dtype=np.uint8),cv2.IMREAD_COLOR)
    if ref is None:raise ValueError('Invalid reference')
    refmask=segment(ref);rcolor=np.zeros_like(ref);rcolor[refmask>127]=(255,0,0)
    cv2.imencode('.png',rcolor)[1].tofile(str(out/'reference_color.png'))
    cap=cv2.VideoCapture(spec['video']); fps=spec['fps'];w=spec['width'];h=spec['height'];n=spec['frames'];ff=spec['ffmpeg']
    def writer(name):
        return subprocess.Popen([ff,'-hide_banner','-loglevel','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s',f'{w}x{h}','-r',str(fps),'-i','pipe:0','-an','-c:v','libx264rgb','-crf','0','-preset','fast',str(out/name)],stdin=subprocess.PIPE)
    procs=[writer(x) for x in ('driving_rgb.mp4','driving_color.mp4','foreground_mask.mp4','background_removed.mp4')]
    covered=0
    try:
        for k in range(n):
            ok,frame=cap.read()
            if not ok:raise RuntimeError('Incomplete source frame count')
            frame=cv2.resize(frame,(w,h),interpolation=cv2.INTER_AREA);mask=segment(frame)
            # Exact training palette: first identity blue on white scene background.
            color=np.full_like(frame,255);color[mask>127]=(255,0,0)
            grow=cv2.dilate(mask,np.ones((9,9),np.uint8));bg=frame.copy();bg[grow>127]=128
            for p,img in zip(procs,(frame,color,cv2.cvtColor(grow,cv2.COLOR_GRAY2BGR),bg)):p.stdin.write(img.tobytes())
            if k==n//2:cv2.imencode('.png',color)[1].tofile(str(out/'driving_color_qc.png'));cv2.imencode('.png',bg)[1].tofile(str(out/'background_qc.png'))
            covered+=1
    finally:
        cap.release()
        for p in procs:p.stdin.close()
        codes=[p.wait() for p in procs]
    if any(codes) or covered!=n:raise RuntimeError('Segmentation output incomplete')
    print(json.dumps({'frames':covered,'providers':session.get_providers()}),flush=True)
if __name__=='__main__':main(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig')))
