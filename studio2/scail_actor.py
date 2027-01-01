"""SCAIL-2 experimental standalone graph based on the native Comfy conditioning interface.
Manual color masks allow the operator to use locally licensed segmentation instead of SAM3.
"""
from __future__ import annotations
import shutil,time,uuid
from pathlib import Path
from . import engines
from .settings import on_g

def graph(prompt,reference,reference_mask,driving,driving_mask,filename,width=384,height=672,length=33,fps=16,seed=42,steps=6):
    if width%32 or height%32 or not 17<=length<=81 or (length-1)%4 or not 8<=fps<=30:raise ValueError('Invalid SCAIL spatial/temporal grid')
    g={}
    def node(i,cls,**inputs):g[str(i)]={'class_type':cls,'inputs':inputs};return [str(i),0]
    model=node(1,'UNETLoader',unet_name='wan2.1_14B_SCAIL_2_int8_convrot.safetensors',weight_dtype='default')
    model=node(2,'LoraLoaderModelOnly',model=model,lora_name='wan2.1_SCAIL_2_DPO_lora_bf16.safetensors',strength_model=1.0)
    model=node(3,'LoraLoaderModelOnly',model=model,lora_name='lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors',strength_model=.8)
    model=node(4,'ModelSamplingSD3',model=model,shift=5.0)
    clip=node(5,'CLIPLoader',clip_name='umt5_xxl_fp8_e4m3fn_scaled.safetensors',type='wan',device='default')
    vae=node(6,'VAELoader',vae_name='wan_2.1_vae.safetensors')
    pos=node(7,'CLIPTextEncode',clip=clip,text=prompt)
    neg=node(8,'CLIPTextEncode',clip=clip,text='bad anatomy, blurred face, duplicate person, flicker, deformed hands, color artifacts')
    ref=node(9,'LoadImage',image=reference);rm=node(10,'LoadImage',image=reference_mask)
    vis=node(11,'CLIPVisionLoader',clip_name='clip_vision_h.safetensors');feat=node(12,'CLIPVisionEncode',clip_vision=vis,image=ref,crop='none')
    drv=node(14,'GetVideoComponents',video=node(13,'LoadVideo',file=driving))
    dm=node(16,'GetVideoComponents',video=node(15,'LoadVideo',file=driving_mask))
    node(17,'WanSCAILToVideo',positive=pos,negative=neg,vae=vae,width=width,height=height,length=length,batch_size=1,pose_strength=1.0,pose_start=0.0,pose_end=1.0,video_frame_offset=0,previous_frame_count=5,replacement_mode=True,reference_image=ref,clip_vision_output=feat,pose_video=drv,pose_video_mask=dm,reference_image_mask=rm)
    lat=node(18,'KSampler',model=model,positive=['17',0],negative=['17',1],latent_image=['17',2],seed=seed,steps=steps,cfg=1.0,sampler_name='euler',scheduler='simple',denoise=1.0)
    images=node(19,'VAEDecodeTiled',samples=lat,vae=vae,tile_size=256,overlap=64,temporal_size=32,temporal_overlap=8)
    video=node(20,'CreateVideo',images=images,fps=fps);node(21,'SaveVideo',video=video,filename_prefix=filename,format='mp4',codec='h264')
    return g

def render(server,prompt,ref,refmask,driving,mask,dest,timeout=3600,**kwargs):
    token=uuid.uuid4().hex; files=[]
    for i,p in enumerate([ref,refmask,driving,mask]):
        p=on_g(Path(p));target=server.folder/'input'/f'scail_{token}_{i}{p.suffix.lower()}';shutil.copy2(p,target);files.append(target.name)
    g=graph(prompt,*files,'SCAIL_'+token,**kwargs);engines.validate_graph(g,engines.req(server.url+'/object_info',timeout=30))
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
    raise TimeoutError('SCAIL rendering timeout')
