from __future__ import annotations
import threading
import time
from pathlib import Path

from . import engines,media,keyframes,actor_swap
from .settings import atomic_json
from .storage import ident
from .managed import ManagedServices


class Pipeline:
    def __init__(self, settings, store):
        self.settings=settings
        self.store=store
        self.stop=threading.Event()
        self.services=ManagedServices(settings)

    def start(self):
        self.thread=threading.Thread(target=self.loop,daemon=True)
        self.thread.start()

    def loop(self):
        while not self.stop.is_set():
            job=self.store.claim()
            if not job:
                self.stop.wait(.6)
                continue
            try:
                self.execute(job)
                self.store.finish(job["id"],"completed")
            except Exception as exc:
                self.store.finish(job["id"],"failed",str(exc)[:4000])

    def shutdown(self):
        self.stop.set()
        self.services.close()

    def execute(self,job):
        try:
            return self._execute(job)
        finally:
            self.services.stop_except()

    def prepare_keyframes(self,p,folder,save):
        if not p.get('cinema') or not any(not s.get('keyframe') or not (folder/s['keyframe']).is_file() for s in p['scenes']):
            return
        self.services.ensure('ltx')
        if not keyframes.available(self.settings):
            raise RuntimeError('Кинорежим: нужны локальные веса FLUX.2 Klein 4B, Qwen 4B и Flux2 VAE. См. STUDIO2.md.')
        save('keyframes')
        size=(1024,576) if p.get('aspect')=='landscape' else (576,1024)
        for s in p['scenes']:
            if s.get('keyframe') and (folder/s['keyframe']).is_file():
                continue
            chars=[c for c in p['characters'] if c['id'] in s['character_ids']]
            refs=[]; descriptions=[]
            for c in chars:
                if c.get('photo') and len(refs)<4:
                    refs.append(self.store.asset('characters',c['id'],c['photo']))
                    descriptions.append(f"Reference image {len(refs)} is {c['name']}: {c['description']}")
                else:
                    descriptions.append(c['name']+': '+c['description'])
            prompt='Photorealistic cinematic film still, grounded physical lighting, natural skin, realistic lens and depth, no subtitles. '+(s.get('keyframe_prompt') or s['prompt'])+'\n'+'\n'.join(descriptions)
            name=ident(s['id'])+'_key.png'
            keyframes.generate(self.settings,prompt,folder/name,refs,size)
            s['keyframe']=name
            save('keyframes')
        engines.release_comfy(self.settings)
        self.services.stop_except()
        save('planned')

    def _execute(self,job):
        id,action=job["project"],job["action"]
        if action=="portrait":
            c=self.store.get("characters",id)
            folder=self.store.directory("characters",id)
            import uuid
            token=uuid.uuid4().hex
            old=folder/(token+".mp4")
            result=folder/(token+".jpg")
            ref=self.store.asset("characters",id,c["photo"]) if c.get("photo") else None
            self.services.ensure('ltx')
            engines.release_comfy(self.settings)
            if keyframes.available(self.settings):
                result=folder/(token+'.png')
                keyframes.generate(self.settings,'Photorealistic studio portrait, same identity and face as reference, natural skin, centered, neutral expression. '+c['description'],result,[ref] if ref else [],(768,768))
            else:
                engines.render(self.settings,"ltx","Photorealistic studio portrait, same identity and face as reference, centered, calm expression. "+c["description"],4,old,ref)
                media.preview(self.settings,old,result)
            c["portrait"]=result.name
            if not c.get("photo"):
                c["photo"]=result.name
            self.store.save("characters",c)
            return
        if action=="voice_preview":
            c=self.store.get("characters",id)
            folder=self.store.directory("characters",id)
            ref=self.store.asset("characters",id,c["voice"]) if c.get("voice") else None
            engines.release_comfy(self.settings)
            import uuid
            dest=folder/(uuid.uuid4().hex+".wav")
            engines.voice(self.settings,"Привет! Это мой голос. Готов сниматься в вашем фильме.",c["voice_description"],dest,ref)
            c["voice_preview"]=dest.name
            self.store.save("characters",c)
            return
        if action in ('swap_scan','swap_render','swap_dub'):
            self.services.stop_except()
            engines.release_comfy(self.settings)
            actor_swap.execute(self.settings,self.store,id,action)
            return
        p=self.store.get("projects",id)
        folder=self.store.directory("projects",id)
        def save(state):
            p["state"]=state
            self.store.save("projects",p)
        try:
            p["error"]=""
            if action in ("plan","auto") and (not p["scenes"] or action=="plan"):
                if any(s.get("clip") for s in p["scenes"]):
                    raise ValueError("Создайте новый проект для новой раскадровки")
                save("planning")
                self.services.ensure('qwen')
                p["scenes"],p["music_prompt"]=engines.plan(self.settings,p)
                self.services.stop_except()
                save("planned")
            if action=="plan":
                self.prepare_keyframes(p,folder,save)
                return
            if not p["scenes"]:
                raise ValueError("Сначала создайте раскадровку")
            if action in ("render","auto"):
                self.prepare_keyframes(p,folder,save)
                save("video")
                engines.release_comfy(self.settings)
                for s in p["scenes"]:
                    if s.get("clip") and (folder/s["clip"]).is_file():
                        continue
                    chars=[c for c in p["characters"] if c["id"] in s["character_ids"]]
                    prompt=s["prompt"]+"\n"+"\n".join(c["description"] for c in chars)
                    engine=s.get("engine") or p["engine"]
                    self.services.ensure(engine)
                    if p.get("native_audio") and engine=="ltx" and s.get("sfx"):
                        prompt += "\nNatural diegetic sound: " + s["sfx"]
                    ref=next((self.store.asset("characters",c["id"],c["photo"]) for c in chars if c.get("photo")),None)
                    if p.get('cinema'):
                        ref=folder/s['keyframe']
                    name=ident(s["id"])
                    clip=folder/(name+".mp4")
                    if p.get('aspect')=='landscape':
                        engines.render(self.settings,engine,prompt,s['seconds'],clip,ref,size=(1024,576))
                    else:
                        engines.render(self.settings,engine,prompt,s['seconds'],clip,ref)
                    media.preview(self.settings,clip,folder/(name+".jpg"))
                    s["clip"],s["preview"]=clip.name,name+".jpg"
                    save("video")
                engines.release_comfy(self.settings)
                self.services.stop_except()
                save("voice")
                if p["narration"]:
                    for s in p["scenes"]:
                        if not s["voice"].strip() or (s.get("voice_file") and (folder/s["voice_file"]).is_file()):
                            continue
                        name=ident(s["id"])
                        dest=folder/(name+".wav")
                        # A single visible cast member can use its own voice. Multiple characters
                        # retain narrator unless the scene is specifically authored for one.
                        chars=[c for c in p["characters"] if c["id"] in s["character_ids"]]
                        c=chars[0] if len(chars)==1 else {}
                        ref=self.store.asset("characters",c["id"],c["voice"]) if c.get("voice") else None
                        description=c.get("voice_description") or p["voice_description"]
                        engines.voice(self.settings,s["voice"],description,dest,ref)
                        # Catch overly long speech before proceeding to export.
                        if media.duration(self.settings,dest)>s["seconds"]*1.35:
                            raise RuntimeError("Сократите озвучку сцены: "+s["title"])
                        s["voice_file"]=dest.name
                        save("voice")
                if p["music"] and not p.get("music_file"):
                    save("music")
                    self.services.ensure('ace')
                    p["music_file"]=engines.music(self.settings,p["music_prompt"],max(10,p["duration"]),folder/"music.wav").name
                    self.services.stop_except()
                    save("music")
            if any(not s.get("clip") or not (folder/s["clip"]).is_file() for s in p["scenes"]):
                raise ValueError("Сначала сгенерируйте все сцены")
            if p.get("narration") and any(s.get("voice","").strip() and
                    (not s.get("voice_file") or not (folder/s["voice_file"]).is_file()) for s in p["scenes"]):
                raise ValueError("Сначала сгенерируйте изменённую озвучку")
            if p.get("music") and not p.get("music_file"):
                raise ValueError("Сначала сгенерируйте музыку")
            save("export")
            final,report=media.export(self.settings,p,folder)
            atomic_json(folder/"qc.json",report)
            p["qc"],p["final"]=report,final.name
            save("completed")
        except Exception as exc:
            p["error"]=str(exc)[:4000]
            save("failed")
            raise


def edit_scenes(store,id,body):
    if store.active(id):
        raise ValueError("Дождитесь завершения задачи")
    p=store.get("projects",id)
    by_id={s["id"]:s for s in p["scenes"]}
    scenes=body["scenes"]
    if not isinstance(scenes,list) or not scenes or len(scenes)>12:
        raise ValueError("Нужно 1–12 сцен")
    result=[]
    known={c["id"] for c in p["characters"]}
    used=set()
    for item in scenes:
        id2=ident(item["id"])
        if id2 not in by_id or id2 in used:
            raise ValueError("Неизвестная или повторная сцена")
        used.add(id2)
        s=by_id[id2]
        prompt=str(item["prompt"]).strip()[:6000]
        seconds=int(item["seconds"])
        ids=item.get("character_ids",s["character_ids"])
        if not prompt or not 2<=seconds<=8 or not isinstance(ids,list) or any(cid not in known for cid in ids):
            raise ValueError("Недопустимая сцена")
        keyprompt=str(item.get("keyframe_prompt",s.get("keyframe_prompt",prompt)))[:6000]
        shot=str(item.get("shot",s.get("shot","")))[:100]
        voice=str(item.get("voice",""))[:2000]
        sfx=str(item.get("sfx",s.get("sfx","")))[:1000]
        engine=item.get("engine") or p["engine"]
        if engine not in ("wan","ltx"):
            raise ValueError("Неизвестный движок сцены")
        if prompt!=s["prompt"] or seconds!=s["seconds"] or ids!=s["character_ids"] or sfx!=s.get("sfx","") or engine!=(s.get("engine") or p["engine"]):
            s["clip"]=s["preview"]=""
        if p.get("cinema") and (keyprompt!=s.get("keyframe_prompt") or ids!=s["character_ids"]):
            s["keyframe"]="";s["clip"]="";s["preview"]=""
        if voice!=s["voice"] or seconds!=s["seconds"] or ids!=s["character_ids"]:
            s["voice_file"]=""
        s.update(prompt=prompt,seconds=seconds,voice=voice,character_ids=ids,sfx=sfx,engine=engine,keyframe_prompt=keyprompt,shot=shot)
        result.append(s)
    total=sum(s["seconds"] for s in result)
    if total>60:
        raise ValueError("Лимит проекта 60 секунд")
    p.update(scenes=result,duration=total,final="",state="planned",error="")
    p.pop("qc",None)
    return store.save("projects",p)
