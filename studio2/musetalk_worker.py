"""Local MuseTalk 1.5 dubbing. Single visible, explicitly authorized actor.
Whisper conditioning and latent inpainting follow MuseTalk's MIT implementation.
All weights are preinstalled by the operator; no network access is needed.
"""
from __future__ import annotations
import json, math, subprocess, sys, time
from pathlib import Path

def main(spec):
    sys.path.insert(0,spec['deps'])
    import cv2, numpy as np, torch, onnxruntime as ort
    from diffusers import AutoencoderKL, UNet2DConditionModel
    from transformers import WhisperFeatureExtractor, WhisperModel
    from insightface.app import FaceAnalysis
    if not torch.cuda.is_available(): raise RuntimeError('CUDA required')
    device='cuda'; dtype=torch.float16
    root=Path(spec['models']); out=Path(spec['out']); out.mkdir(parents=True,exist_ok=True)
    ff=spec['ffmpeg']; fps=25
    def run(cmd): return subprocess.run(cmd,check=True)
    cap=cv2.VideoCapture(spec['video']); origfps=cap.get(cv2.CAP_PROP_FPS); frames=int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); cap.release()
    if not 0<origfps<=120 or not 1<=frames<=1800:raise ValueError('Unsupported source frame count')
    duration=frames/origfps
    if not .5<=duration<=30: raise ValueError('Dubbing trial supports 0.5–30 seconds')
    source=out/'dub_input_cfr.mp4'
    run([ff,'-hide_banner','-loglevel','error','-y','-i',spec['video'],'-vf','fps=25','-an','-c:v','libx264','-crf','15',str(source)])
    cap=cv2.VideoCapture(str(source)); n=int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); w=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); h=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if n<1 or not 0<w<=3840 or not 0<h<=2160 or w%2 or h%2:raise ValueError('Invalid source geometry')
    raw=subprocess.check_output([ff,'-hide_banner','-loglevel','error','-i',spec['audio'],'-af','apad','-t',str(n/fps),'-ac','1','-ar','16000','-f','f32le','pipe:1'])
    audio=np.frombuffer(raw,dtype='<f4').copy()
    if len(audio)<n*640:audio=np.pad(audio,(0,n*640-len(audio)))
    whisper=WhisperModel.from_pretrained(str(root/'whisper'),local_files_only=True).to(device=device,dtype=dtype).eval()
    feature=WhisperFeatureExtractor.from_pretrained(str(root/'whisper'),local_files_only=True)
    with torch.inference_mode():
        hidden=whisper.encoder(feature(audio,sampling_rate=16000,return_tensors='pt').input_features.to(device,dtype),output_hidden_states=True).hidden_states
        features=torch.stack(hidden,dim=2)[:,:math.floor(len(audio)/320)]
        features=torch.cat((torch.zeros_like(features[:,:4]),features,torch.zeros_like(features[:,:12])),dim=1)
        prompts=torch.cat([features[:,2*i:2*i+10] for i in range(n)],dim=0).reshape(n,50,384)
        x=torch.arange(50,device=device,dtype=torch.float32)[:,None]*torch.exp(torch.arange(0,384,2,device=device,dtype=torch.float32)*(-math.log(10000)/384))
        pe=torch.empty(50,384,device=device,dtype=dtype);pe[:,0::2]=x.sin();pe[:,1::2]=x.cos();prompts=prompts+pe
    del whisper
    torch.cuda.empty_cache()
    config=json.loads((root/'musetalkV15'/'musetalk.json').read_text());unet=UNet2DConditionModel.from_config(config)
    unet.load_state_dict(torch.load(root/'musetalkV15'/'unet.pth',map_location='cpu',weights_only=True),strict=True);unet=unet.to(device=device,dtype=dtype).eval()
    vae=AutoencoderKL.from_pretrained(str(root/'sd-vae'),local_files_only=True).to(device=device,dtype=dtype).eval()
    if hasattr(ort,'preload_dlls'):ort.preload_dlls()
    pack=Path(spec['face_models'])/'models'/'buffalo_l'
    if not (pack/'det_10g.onnx').is_file():raise FileNotFoundError('Existing licensed detection pack required')
    analyser=FaceAnalysis(name='buffalo_l',root=spec['face_models'],allowed_modules=['detection'],providers=['CUDAExecutionProvider','CPUExecutionProvider'])
    analyser.prepare(ctx_id=0,det_size=(640,640),det_thresh=.5)
    if any('CUDAExecutionProvider' not in m.session.get_providers() for m in analyser.models.values()):raise RuntimeError('GPU face detector unavailable')
    temp=out/'dub_video_only.mp4'; final=out/'dubbed.mp4';proc=subprocess.Popen([ff,'-hide_banner','-loglevel','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s',f'{w}x{h}','-r',str(fps),'-i','pipe:0','-an','-c:v','libx264','-crf','17','-pix_fmt','yuv420p',str(temp)],stdin=subprocess.PIPE)
    yy,xx=np.mgrid[0:256,0:256]
    prior=None; covered=0; processed=0;t=time.monotonic()
    try:
        with torch.inference_mode():
            while processed<n:
                ok,frame=cap.read()
                if not ok:break
                faces=analyser.get(frame)
                if len(faces)>1:raise ValueError('Single-actor dubbing only; multiple faces detected')
                if len(faces)==1:
                    x1,y1,x2,y2=faces[0].bbox;bw=x2-x1;bh=y2-y1;cx=(x1+x2)/2;cy=(y1+y2)/2+bh*.05;side=max(bw,bh)*1.20
                    box=np.array([cx-side/2,cy-side/2,cx+side/2,cy+side/2])
                    if prior is not None:box=prior*.25+box*.75
                    prior=box
                    x1,y1,x2,y2=np.clip(box,[0,0,0,0],[w-1,h-1,w,h]).astype(int)
                    if min(x2-x1,y2-y1)>=64:
                        roi=frame[y1:y2,x1:x2];crop=cv2.resize(roi,(256,256),interpolation=cv2.INTER_LANCZOS4)
                        x=torch.from_numpy(crop[:,:,::-1].copy()).permute(2,0,1)[None].to(device,dtype)/255
                        masked=x.clone();masked[:,:,128:,:]=0
                        lat=vae.encode(torch.cat((masked,x),dim=0)*2-1).latent_dist.mode()*vae.config.scaling_factor
                        latent=torch.cat((lat[0:1],lat[1:2]),dim=1)
                        pred=unet(latent,torch.tensor([0],device=device),encoder_hidden_states=prompts[processed:processed+1]).sample
                        decoded=((vae.decode(pred/vae.config.scaling_factor).sample/2+.5).clamp(0,1)[0].permute(1,2,0).float().cpu().numpy()*255).astype(np.uint8)[:,:,::-1]
                        # Landmark-guided narrow feather: preserve original nose, beard, chin, and neck.
                        mouth=(faces[0].kps[3:5]-np.array([x1,y1]))*256/np.array([x2-x1,y2-y1])
                        mx,my=mouth.mean(axis=0);span=max(24,float(np.linalg.norm(mouth[0]-mouth[1])))
                        mask=np.clip((1-((xx-mx)/(span*.92))**2-((yy-my-4)/(span*.64))**2)*4,0,1).astype(np.float32)
                        patch=cv2.resize(decoded,(x2-x1,y2-y1));alpha=cv2.resize(mask,(x2-x1,y2-y1))[:,:,None]
                        frame[y1:y2,x1:x2]=np.clip(roi*(1-alpha)+patch*alpha,0,255).astype(np.uint8);covered+=1
                else: prior=None
                proc.stdin.write(frame.tobytes());processed+=1
                if processed%25==0:print(json.dumps({'processed':processed,'total':n}),flush=True)
    finally:
        cap.release();proc.stdin.close();rc=proc.wait()
    if rc or processed!=n or covered/n<.9:raise RuntimeError(f'Insufficient confident face coverage: {covered}/{n}')
    run([ff,'-hide_banner','-loglevel','error','-y','-i',str(temp),'-i',spec['audio'],'-map','0:v:0','-map','1:a:0','-af','apad','-t',str(n/fps),'-vf',"drawtext=fontfile='C\\:/Windows/Fonts/arial.ttf':text='SYNTHETIC DUB':fontsize=18:fontcolor=white:box=1:boxcolor=black@0.5:x=w-tw-12:y=12",'-c:v','libx264','-crf','17','-c:a','aac','-movflags','+faststart',str(final)])
    report={'frames':n,'covered':covered,'fps':fps,'width':w,'height':h,'elapsed_seconds':round(time.monotonic()-t,2),'final':final.name,'lip_sync':True,'model':'MuseTalk 1.5','coverage':round(covered/n,4)}
    (out/'dub_result.json').write_text(json.dumps(report,indent=2));print(json.dumps(report),flush=True)
if __name__=='__main__':main(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig')))
