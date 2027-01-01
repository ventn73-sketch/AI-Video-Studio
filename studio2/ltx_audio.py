"""LTX audio-conditioned new shot, not a dubbing edit of existing video.
The audio latents are locked (zero noise mask), using the original waveform in output.
"""
from __future__ import annotations
import time,uuid,shutil,subprocess
from pathlib import Path
from . import engines
from .settings import on_g


def graph(prompt,seconds,filename,image,audio,seed=42,size=(1024,576)):
    if type(seconds) is not int or not 2<=seconds<=8:raise ValueError('2-8 s integer clip duration')
    g=engines.ltx_graph(prompt,seconds,filename,image,True,seed,size)
    def n(id,cls,**inputs):g[id]={'class_type':cls,'inputs':inputs};return [id,0]
    wav=n('a2v_load','LoadAudio',audio=audio)
    trimmed=n('a2v_trim','TrimAudioDuration',audio=wav,start_index=0,duration=seconds)
    latent=n('a2v_encode','LTXVAudioVAEEncode',audio=trimmed,audio_vae=['5575:5570',0])
    mask=n('a2v_zero','SolidMask',value=0.0,width=1024,height=1024)
    masked=n('a2v_lock','SetLatentNoiseMask',samples=latent,mask=mask)
    g['5514:4528']['inputs']['audio_latent']=masked
    g['5518:4849']['inputs']['audio']=trimmed
    g.pop('5514:3980',None);g.pop('5514:5000',None);g.pop('5518:4848',None)
    return g


def render(settings,server,prompt,seconds,reference,audio,dest,size=(1024,576),timeout=1200):
    token=uuid.uuid4().hex; inp=server.folder/'input';out=server.folder/'output'; img=inp/(token+'.png'); wav=inp/(token+'.wav')
    shutil.copy2(on_g(Path(reference)),img)
    subprocess.run([settings.executable('ffmpeg'),'-hide_banner','-loglevel','error','-y','-i',str(on_g(Path(audio))),'-af','apad','-t',str(seconds),'-ar','48000','-ac','2',str(wav)],check=True,env=settings.env())
    g=graph(prompt,seconds,'Dialogue_'+token,img.name,wav.name,seed=42,size=size)
    engines.validate_graph(g,engines.req(server.url+'/object_info',timeout=30))
    response=engines.req(server.url+'/prompt',{'prompt':g},timeout=60);job=response.get('prompt_id')
    if not job or response.get('node_errors'):raise RuntimeError(str(response)[:2500])
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        h=engines.req(server.url+'/history/'+job,timeout=30).get(job)
        if h:
            if h.get('status',{}).get('status_str')=='error':raise RuntimeError(str(h['status']['messages'])[-2200:])
            if h.get('status',{}).get('completed'):
                source=engines.output_file(h,out);shutil.copy2(source,on_g(Path(dest)));return dest
        time.sleep(3)
    raise TimeoutError('LTX A2V render timeout')
