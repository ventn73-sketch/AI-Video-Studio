"""Synthetic one-actor benchmark controls for WAN Animate; use official DWPose output.
The GrabCut mask is a bounded experimental baseline, not production multi-actor segmentation.
An explicit user-supplied mask video can be passed to wan_actor.render instead.
"""
from __future__ import annotations
import json,sys,subprocess
from pathlib import Path

def main(spec):
    import cv2,torch,numpy as np,onnxruntime as ort
    from types import SimpleNamespace
    root=Path(spec['dwpose_code'])
    sys.path.insert(0,str(root))
    from dwpose.wholebody import Wholebody
    from dwpose import draw_pose
    # The official Wholebody class stores sessions. Supply verified local paths rather than its relative download cache.
    model=Wholebody.__new__(Wholebody)
    providers=['CUDAExecutionProvider','CPUExecutionProvider']
    if hasattr(ort,'preload_dlls'):ort.preload_dlls()
    model.session_det=ort.InferenceSession(str(Path(spec['models'])/'yolox_l.onnx'),providers=providers)
    model.session_pose=ort.InferenceSession(str(Path(spec['models'])/'dw-ll_ucoco_384.onnx'),providers=providers)
    for session in [model.session_det,model.session_pose]:
        if 'CUDAExecutionProvider' not in session.get_providers():raise RuntimeError('DWPose CUDA unavailable')
    out=Path(spec['out']);out.mkdir(parents=True,exist_ok=True);capture=cv2.VideoCapture(spec['video']);w=int(spec['width']);h=int(spec['height']);fps=spec['fps'];needed=int(spec['frames']);ff=spec['ffmpeg']
    def writer(name,width,height):
        return subprocess.Popen([ff,'-hide_banner','-loglevel','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s',f'{width}x{height}','-r',str(fps),'-i','pipe:0','-an','-c:v','libx264','-crf','0','-preset','fast','-pix_fmt','yuv420p',str(out/name)],stdin=subprocess.PIPE)
    procs=[writer('pose.mp4',w,h),writer('face.mp4',512,512),writer('mask.mp4',w,h),writer('driving.mp4',w,h)]
    prior=None;fallbacks=0;n=0
    try:
        while n<needed:
            ok,img=capture.read()
            if not ok:break
            img=cv2.resize(img,(w,h),interpolation=cv2.INTER_AREA);pts,scores=model(img)
            if len(pts)!=1:raise ValueError(f'Expected one clearly detected person, frame {n}: {len(pts)}')
            pts=pts[0];scores=scores[0];good=pts[scores>.30]
            if len(good)<6:raise ValueError(f'Pose incomplete in frame {n}')
            # OpenPose convention from official DWPose implementation.
            p=pts.copy();p[:,0]/=w;p[:,1]/=h;body=p[:18].copy();ids=np.where(scores[:18]>.3,np.arange(18),-1)[None,:];p[scores<.3]=-1
            canvas=draw_pose({'bodies':{'candidate':body,'subset':ids},'hands':np.stack([p[92:113],p[113:134]]),'faces':p[24:92][None,:]},h,w)
            # Crop a face-control image, not a face replacement image. A face hidden by turning uses black.
            fpts=pts[24:92][scores[24:92]>.3];face=np.zeros((512,512,3),np.uint8)
            if len(fpts)>=10:
                lo=fpts.min(0);hi=fpts.max(0);center=(lo+hi)/2;side=max(32,float(max(hi-lo))*1.65);x0,y0=np.maximum(0,center-side/2).astype(int);x1,y1=np.minimum((w,h),center+side/2).astype(int)
                if x1>x0 and y1>y0:face=cv2.resize(img[y0:y1,x0:x1],(512,512),interpolation=cv2.INTER_LINEAR)
            lo=good.min(0);hi=good.max(0);pad=max(12,float(max(hi-lo))*.13);x0,y0=np.maximum(1,lo-pad).astype(int);x1,y1=np.minimum((w-1,h-1),hi+pad).astype(int);rect=(x0,y0,max(2,x1-x0),max(2,y1-y0))
            raw=np.zeros((h,w),np.uint8)
            try:
                cv2.grabCut(img,raw,rect,np.zeros((1,65),np.float64),np.zeros((1,65),np.float64),2,cv2.GC_INIT_WITH_RECT)
                mask=np.where((raw==cv2.GC_FGD)|(raw==cv2.GC_PR_FGD),255,0).astype(np.uint8)
                if cv2.countNonZero(mask)<.10*rect[2]*rect[3]:raise ValueError('segmentation too small')
            except (cv2.error,ValueError):
                fallbacks+=1;mask=np.zeros((h,w),np.uint8);mask[y0:y1,x0:x1]=255
            mask=cv2.dilate(mask,np.ones((7,7),np.uint8));
            if prior is not None:mask=cv2.bitwise_or(mask,prior)  # bounded one-frame temporal support; original only
            prior=mask.copy() if prior is None else cv2.dilate(np.where((raw==cv2.GC_FGD)|(raw==cv2.GC_PR_FGD),255,0).astype(np.uint8),np.ones((7,7),np.uint8))
            for p,frame in zip(procs,[canvas,face,cv2.cvtColor(mask,cv2.COLOR_GRAY2BGR),img]):p.stdin.write(frame.tobytes())
            n+=1
    finally:
        capture.release()
        for p in procs:p.stdin.close()
        failed=[p.wait() for p in procs]
    if any(failed) or n!=needed:raise RuntimeError(f'Controls incomplete: {n}/{needed}')
    print(json.dumps({'frames':n,'fallback_rectangles':fallbacks,'providers':model.session_pose.get_providers()}),flush=True)
    if fallbacks>n*.2:raise RuntimeError('Experimental segmentation insufficient; supply a manual mask instead')

if __name__=='__main__':main(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig')))
