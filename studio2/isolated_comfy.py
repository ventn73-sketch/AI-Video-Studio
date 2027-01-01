"""Read-only use of existing ComfyUI code/weights with isolated runtime directories."""
from __future__ import annotations
from pathlib import Path
import subprocess,time,socket
from . import engines
from .settings import on_g

class IsolatedComfy:
    def __init__(self,settings,folder,port=8192):
        self.settings=settings;self.folder=on_g(Path(folder));self.port=port;self.proc=None
        self.url=f'http://127.0.0.1:{port}'
    def __enter__(self):
        with socket.socket() as sock:
            sock.settimeout(.3)
            if sock.connect_ex(('127.0.0.1',self.port))==0:raise RuntimeError('Isolated port occupied')
        base=self.folder
        for d in ('input','output','temp','user','models','custom_nodes','previews'):(base/d).mkdir(parents=True,exist_ok=True)
        shared=Path(r'G:\ComfyUI_Wan\ComfyUI\models')
        extra=base/'extra_model_paths.yaml'
        extra.write_text('shared:\n  base_path: '+str(shared).replace('\\','/')+'\n'+''.join('  '+k+': '+k+'/\n' for k in ['diffusion_models','text_encoders','vae','clip_vision','loras','latent_upscale_models','checkpoints','controlnet','audio_encoders','model_patches'])+'cinema:\n  base_path: G:/AI-Video-Studio-2/Cinema-Models/\n  diffusion_models: .\n  clip_vision: .\n  loras: .\n',encoding='utf-8')
        exe=Path(r'G:\ComfyUI_Sonder_Test\python_embeded\python.exe');main=Path(r'G:\ComfyUI_Sonder_Test\ComfyUI\main.py')
        env=self.settings.env();env['PYTHONDONTWRITEBYTECODE']='1'
        args=[str(exe),'-s',str(main),'--base-directory',str(base),'--input-directory',str(base/'input'),'--output-directory',str(base/'output'),'--temp-directory',str(base/'temp'),'--user-directory',str(base/'user'),'--previews-directory',str(base/'previews'),'--extra-model-paths-config',str(extra),'--listen','127.0.0.1','--port',str(self.port),'--disable-auto-launch','--disable-assets','--disable-all-custom-nodes','--lowvram']
        self.log=(base/'server.log').open('ab');self.proc=subprocess.Popen(args,cwd=base,env=env,stdin=subprocess.DEVNULL,stdout=self.log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            end=time.monotonic()+180
            while time.monotonic()<end:
                if self.proc.poll() is not None:raise RuntimeError('Isolated Comfy exited; see server.log')
                try:
                    if engines.req(self.url+'/system_stats',timeout=2):return self
                except Exception:pass
                time.sleep(2)
            raise TimeoutError('Isolated server startup timeout')
        except BaseException:
            self.__exit__(None,None,None);raise
    def __exit__(self,*args):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait(timeout=10)
        if getattr(self,'log',None):self.log.close()
