"""Studio queue adapter for isolated local face replacement."""
from __future__ import annotations
import base64,json,shutil,subprocess,uuid
from pathlib import Path
from .settings import on_g,atomic_json

VIDEO={'.mp4','.mov','.mkv','.webm','.avi'}
IMAGE={'.png','.jpg','.jpeg','.webp'}
AUDIO={'.wav','.mp3','.m4a','.flac'}
PYTHON=Path(r'G:\ComfyUI_Wan\python_embeded\python.exe')
MODELS=Path(r'G:\ComfyUI_Wan\ComfyUI\models\insightface')


def save_input(folder, value, name, extset):
    if not isinstance(value,dict):raise ValueError('Выберите файл')
    if value.get('path'):
        src=on_g(Path(value['path']))
        if not src.is_file() or src.suffix.lower() not in extset:raise ValueError('Нужен разрешённый локальный медиафайл на G:')
        dest=folder/(name+src.suffix.lower());shutil.copy2(src,dest);return dest.name
    ext=Path(str(value.get('name',''))).suffix.lower()
    if ext not in extset:raise ValueError('Неподдерживаемый формат')
    raw=base64.b64decode(value['data'],validate=True)
    if not raw or len(raw)>30*1024*1024:raise ValueError('До 30 МБ через загрузку; для больших файлов укажите путь на G:')
    dest=folder/(name+ext);dest.write_bytes(raw);return dest.name


def create(store,body):
    if body.get('authorized') is not True or body.get('model_license') is not True:
        raise ValueError('Подтвердите разрешённые материалы и право на локальное исследовательское использование моделей')
    id=uuid.uuid4().hex; folder=store.directory('actorswap',id);folder.mkdir(parents=True)
    time=float(body.get('anchor_seconds',0))
    if not 0<=time<=3600:raise ValueError('Некорректное время кадра')
    video=save_input(folder,body.get('video'),'input',VIDEO)
    item={'id':id,'video':video,'anchor_seconds':time,'state':'new','mapping':[],'final':'','error':'','authorized':True,'model_license':True}
    store.save('actorswap',item); store.enqueue(id,'swap_scan');return item


def configure(store,body):
    id=body['id'];item=store.get('actorswap',id);folder=store.directory('actorswap',id)
    if store.active(id) or item.get('state') not in ('scanned','completed','failed'):raise ValueError('Дождитесь анализа кадра')
    if body.get('authorized') is not True:raise ValueError('Подтвердите право использовать референсы и замещающий звук')
    mappings=body.get('mapping',[])
    if not 1<=len(mappings)<=8:raise ValueError('Выберите от одного до восьми актёров')
    nums=[int(x['actor']) for x in mappings]
    if len(set(nums))!=len(nums) or min(nums)<1 or max(nums)>int(item.get('faces',0)):raise ValueError('Номера должны быть уникальны и видны на кадре')
    token=uuid.uuid4().hex
    item['mapping']=[{'actor':n,'reference':save_input(folder,m['reference'],'ref_'+token+'_'+str(n),IMAGE|VIDEO)} for n,m in zip(nums,mappings)]
    item['audio']=save_input(folder,body['audio'],'audio_'+token,AUDIO) if body.get('audio') else ''
    item['final']='';item['error']='';item['state']='queued';store.save('actorswap',item);store.enqueue(id,'swap_render');return item


def create_dub(store,body):
    if body.get('authorized') is not True or body.get('model_license') is not True:
        raise ValueError('Confirm authorization for source and voice and detection model license')
    id=uuid.uuid4().hex;folder=store.directory('actorswap',id);folder.mkdir(parents=True)
    video=save_input(folder,body.get('video'),'input',VIDEO)
    audio=save_input(folder,body.get('audio'),'dialogue',AUDIO)
    item={'id':id,'mode':'dub','video':video,'audio':audio,'state':'queued','final':'','error':'','authorized':True,'model_license':True}
    store.save('actorswap',item);store.enqueue(id,'swap_dub');return item


def execute_dub(settings,store,id,item,folder):
    worker=Path(__file__).with_name('musetalk_worker.py');jobworker=folder/worker.name
    base=Path(r'G:\AI-Video-Studio-2')
    models=base/'Cinema-Models'/'MuseTalk';deps=base/'Cinema-Tools'/'MuseTalk-deps'
    try:
        for p in (PYTHON,worker,models/'musetalkV15'/'unet.pth',models/'sd-vae'/'diffusion_pytorch_model.safetensors',models/'whisper'/'model.safetensors',deps/'diffusers'):
            if not p.exists():raise FileNotFoundError(f'Local MuseTalk prerequisite missing: {p.name}')
        shutil.copy2(worker,jobworker)
        spec={'deps':str(deps),'models':str(models),'out':str(folder),'video':str(store.asset('actorswap',id,item['video'])),'audio':str(store.asset('actorswap',id,item['audio'])),'ffmpeg':settings.executable('ffmpeg'),'face_models':str(MODELS)}
        p=folder/'dub_spec.json';atomic_json(p,spec);env=settings.env();env['PYTHONDONTWRITEBYTECODE']='1';env['ORT_TENSORRT_ENGINE_CACHE_ENABLE']='0'
        item['state']='running';store.save('actorswap',item)
        log=folder/'dub.log'
        with log.open('w',encoding='utf-8') as f:
            run=subprocess.run([str(PYTHON),'-s',str(jobworker),str(p)],cwd=folder,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=3600)
        if run.returncode:raise RuntimeError(log.read_text(encoding='utf-8',errors='replace')[-1800:])
        item.update(json.loads((folder/'dub_result.json').read_text(encoding='utf-8')));item['state']='completed';item['error']='';store.save('actorswap',item)
    except Exception as exc:
        item['state']='failed';item['error']=str(exc)[:2000];store.save('actorswap',item);raise


def execute(settings,store,id,action):
    item=store.get('actorswap',id);folder=store.directory('actorswap',id)
    if not item.get('authorized') or not item.get('model_license'):raise ValueError('Missing authorization')
    if action=='swap_dub':return execute_dub(settings,store,id,item,folder)
    if not PYTHON.is_file() or not MODELS.is_dir():raise RuntimeError('Не найдена существующая локальная среда InsightFace. Автоматических загрузок нет.')
    worker=Path(__file__).with_name('actor_swap_worker.py'); tracker=worker.with_name('actor_tracking.py')
    # Bundled worker sources copied into the per-job G: directory so the GPU subprocess can import them.
    if not worker.is_file() or not tracker.is_file():raise RuntimeError('Отсутствуют worker scripts')
    jobworker=folder/'actor_swap_worker.py';shutil.copy2(worker,jobworker);shutil.copy2(tracker,folder/'actor_tracking.py')
    spec={'action':'scan' if action=='swap_scan' else 'render','video':str(store.asset('actorswap',id,item['video'])),'out':str(folder),'models':str(MODELS),'anchor_seconds':item['anchor_seconds'],'ffmpeg':settings.executable('ffmpeg'),'mapping':[{'actor':m['actor'],'reference':str(store.asset('actorswap',id,m['reference']))} for m in item.get('mapping',[])]}
    if item.get('audio'):spec['audio']=str(store.asset('actorswap',id,item['audio']))
    spec_path=folder/'worker_spec.json';atomic_json(spec_path,spec);item['state']='running';store.save('actorswap',item)
    env=settings.env();env['PYTHONDONTWRITEBYTECODE']='1';env['ORT_TENSORRT_ENGINE_CACHE_ENABLE']='0'
    log=folder/'worker.log'
    try:
        with log.open('w',encoding='utf-8') as f:
            run=subprocess.run([str(PYTHON),'-s',str(jobworker),str(spec_path)],cwd=folder,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=3600)
        if run.returncode:raise RuntimeError(log.read_text(encoding='utf-8',errors='replace')[-1800:])
        report=json.loads((folder/'worker_result.json').read_text(encoding='utf-8'))
        item.update(report);item['state']='scanned' if action=='swap_scan' else 'completed';item['error']='';store.save('actorswap',item)
    except Exception as exc:
        item['state']='failed';item['error']=str(exc)[:2000];store.save('actorswap',item);raise
