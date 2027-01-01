"""WAN Animate 14B graph for masked character replacement with prepared controls.
A separate experimental backend. No automatic download or claim of GPU compatibility.
"""
from __future__ import annotations
import time,uuid,shutil
from pathlib import Path
from . import engines
from .settings import on_g


def graph(prompt,reference,background,pose,face,mask,filename,width=512,height=288,length=33,fps=16,seed=42,steps=14,cfg=4.0):
    if width%16 or height%16 or not 17<=length<=77 or (length-1)%4 or not 8<=fps<=30:raise ValueError('Incompatible WAN temporal/spatial grid')
    g={}
    def n(id,cls,**inputs):g[str(id)]={'class_type':cls,'inputs':inputs};return [str(id),0]
    unet=n(1,'UNETLoader',unet_name='wan2.2_animate_14B_int8_convrot.safetensors',weight_dtype='default')
    model=n(2,'ModelSamplingSD3',model=unet,shift=5.0)
    clip=n(3,'CLIPLoader',clip_name='umt5_xxl_fp8_e4m3fn_scaled.safetensors',type='wan',device='default')
    vae=n(4,'VAELoader',vae_name='wan_2.1_vae.safetensors')
    pos=n(5,'CLIPTextEncode',clip=clip,text=prompt);neg=n(6,'CLIPTextEncode',clip=clip,text='extra limbs, distorted hands, blurry face, flicker, identity changes, wrong clothing, distorted background')
    ref=n(7,'LoadImage',image=reference);vision=n(8,'CLIPVisionLoader',clip_name='clip_vision_h.safetensors');embed=n(9,'CLIPVisionEncode',clip_vision=vision,image=ref,crop='center')
    def vid(id,name):return n(id+1,'GetVideoComponents',video=n(id,'LoadVideo',file=name))
    bg=vid(10,background);ps=vid(12,pose);fa=vid(14,face);mk=vid(16,mask)
    ms=n(18,'ImageToMask',image=mk,channel='red')
    n(19,'WanAnimateToVideo',positive=pos,negative=neg,vae=vae,width=width,height=height,length=length,batch_size=1,clip_vision_output=embed,reference_image=ref,face_video=fa,pose_video=ps,background_video=bg,character_mask=ms,continue_motion_max_frames=5,video_frame_offset=0)
    samples=n(20,'KSampler',model=model,positive=['19',0],negative=['19',1],latent_image=['19',2],seed=seed,steps=steps,cfg=cfg,sampler_name='uni_pc',scheduler='simple',denoise=1.0)
    trimmed=n(21,'TrimVideoLatent',samples=samples,trim_amount=['19',3]);img=n(22,'VAEDecodeTiled',samples=trimmed,vae=vae,tile_size=256,overlap=64,temporal_size=32,temporal_overlap=8)
    video=n(23,'CreateVideo',images=img,fps=fps);n(24,'SaveVideo',video=video,filename_prefix=filename,format='mp4',codec='h264')
    return g


def render(server,prompt,reference,background,pose,face,mask,dest,timeout=3600,**kwargs):
    token=uuid.uuid4().hex; filemap=[]
    for index,p in enumerate([reference,background,pose,face,mask]):
        p=on_g(Path(p));f=server.folder/'input'/f'body_{token}_{index}{p.suffix.lower()}';shutil.copy2(p,f);filemap.append(f.name)
    g=graph(prompt,*filemap,'ActorBody_'+token,**kwargs);engines.validate_graph(g,engines.req(server.url+'/object_info',timeout=30))
    response=engines.req(server.url+'/prompt',{'prompt':g},timeout=60);id=response.get('prompt_id')
    if not id or response.get('node_errors'):raise RuntimeError(str(response)[:2500])
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        h=engines.req(server.url+'/history/'+id,timeout=30).get(id)
        if h:
            if h.get('status',{}).get('status_str')=='error':raise RuntimeError(str(h['status']['messages'])[-2000:])
            if h.get('status',{}).get('completed'):
                source=engines.output_file(h,server.folder/'output');shutil.copy2(source,on_g(Path(dest)));return dest
        time.sleep(4)
    raise TimeoutError('WAN Animate timeout')
