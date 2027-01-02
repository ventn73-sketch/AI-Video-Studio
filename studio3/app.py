"""Loopback-only UI and API; Python standard library, no cloud services."""
from __future__ import annotations
import argparse
import json
import mimetypes
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit,unquote
from pathlib import Path

from .settings import Settings,local
from .storage import Store
from .continuity import choose
from . import photos, video_edits, h3, director, gallery, lora
from .pipeline import Pipeline,edit_scenes
from .engines import req
from .privacy import LibraryPrivacy

WEB=Path(__file__).parent/"web"
MAX_JSON=44*1024*1024


def build_server(settings,port=8788):
    token=secrets.token_urlsafe(32)
    privacy=LibraryPrivacy(settings.home)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def safe_host(self):
            return self.headers.get("Host") in {f"127.0.0.1:{self.server.server_port}",f"localhost:{self.server.server_port}"}
        def unlocked(self):
            return privacy.unlocked(self.headers.get("Cookie"))
        def check_private(self, group, pid):
            if group in {"photos","edits"} and store.get(group,pid).get("private") and not self.unlocked():
                raise PermissionError("Приватная библиотека заблокирована")
        def respond(self,status,data,kind="application/json; charset=utf-8",extra=None):
            if not isinstance(data,bytes):
                data=json.dumps(data,ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type",kind)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Content-Security-Policy","default-src 'self'; img-src 'self' data:; media-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
            for k,v in (extra or {}).items():
                self.send_header(k,v)
            self.end_headers()
            self.wfile.write(data)
        def do_GET(self):
            if not self.safe_host():
                return self.respond(403,{"error":"Локальный доступ"})
            try:
                path=urlsplit(self.path).path
                if path in ("/","/app.js","/style.css"):
                    file=WEB/({"/":"index.html","/app.js":"app.js","/style.css":"style.css"}[path])
                    data=file.read_bytes()
                    if path=="/":
                        data=data.replace(b"__TOKEN__",token.encode())
                    return self.respond(200,data,mimetypes.guess_type(file)[0]+"; charset=utf-8")
                if path=="/api/state":
                    photos_list, edits_list = store.list("photos"), store.list("edits")
                    private_ids={p["id"] for p in photos_list+edits_list if p.get("private")}
                    unlocked=self.unlocked()
                    return self.respond(200,{"edits":[p for p in edits_list if unlocked or not p.get("private")],
                        "photos":[p for p in photos_list if unlocked or not p.get("private")],
                        "projects":store.list("projects"),"characters":store.list("characters"),"h3":store.list("h3"),"gallery":gallery.entries(store),"loras":lora.catalog(),"sdxl_checkpoints":lora.checkpoints(),
                        "jobs":[j for j in store.jobs() if unlocked or j["project"] not in private_ids],
                        "privacy":{"configured":privacy.configured(),"unlocked":unlocked},
                        "settings":settings.data})
                if path=="/api/status":
                    flags={}
                    for name,url in (("Qwen4",settings.data["qwen_url"]+"/models"),
                                     ("WAN 2.2",settings.data["engines"]["wan"]["url"]+"/system_stats"),
                                     ("LTX-2.5",settings.data["engines"]["ltx"]["url"]+"/system_stats"),
                                     ("ACE-Step",settings.data["ace_url"]+"/health")):
                        try:
                            req(url,timeout=2)
                            flags[name]="Сервис отвечает"
                            if name in ("WAN 2.2","LTX-2.5"):
                                cfg=settings.data["engines"]["wan" if name=="WAN 2.2" else "ltx"]
                                if not (Path(cfg["input"]).is_dir() and Path(cfg["output"]).is_dir()):
                                    flags[name]+="; проверьте каталоги input/output, включая вложенную папку ComfyUI"
                        except Exception:
                            flags[name]="Сервис не отвечает"
                    flags["VoxCPM2"]="Файлы найдены" if Path(settings.data["voxcpm_python"]).is_file() and Path(settings.data["voxcpm_model"]).is_dir() else "Проверьте пути"
                    try:
                        video_edits.config(settings)
                        flags["WanGP"]="Отдельная установка найдена; GPU ещё не проверен"
                    except Exception as exc:
                        flags["WanGP"]=str(exc)[:300]
                    return self.respond(200,flags)
                if path.startswith("/media/"):
                    _,_,group,id,filename=path.split("/",4)
                    self.check_private(group,id)
                    file=store.asset(group,id,unquote(filename))
                    size=file.stat().st_size
                    first,last=0,size-1
                    code=200
                    header=self.headers.get("Range","")
                    if header:
                        if not header.startswith("bytes=") or "," in header:
                            return self.respond(416,{"error":"Неверный диапазон"})
                        start,end=header[6:].split("-",1)
                        first=int(start) if start else max(0,size-int(end))
                        last=min(size-1,int(end)) if start and end else size-1
                        if first>last or first<0 or last>=size:
                            return self.respond(416,{"error":"Неверный диапазон"},extra={"Content-Range":f"bytes */{size}"})
                        code=206
                    self.send_response(code)
                    self.send_header("Content-Type",mimetypes.guess_type(file)[0] or "application/octet-stream")
                    self.send_header("Content-Length",str(last-first+1))
                    self.send_header("Accept-Ranges","bytes")
                    self.send_header("Cache-Control","no-store")
                    self.send_header("X-Content-Type-Options","nosniff")
                    if code==206:
                        self.send_header("Content-Range",f"bytes {first}-{last}/{size}")
                    self.end_headers()
                    with file.open("rb") as src:
                        src.seek(first)
                        remaining=last-first+1
                        while remaining:
                            block=src.read(min(128*1024,remaining))
                            if not block: break
                            self.wfile.write(block)
                            remaining-=len(block)
                    return
                return self.respond(404,{"error":"Не найдено"})
            except PermissionError as exc:
                return self.respond(403,{"error":str(exc)})
            except (BrokenPipeError,ConnectionResetError):
                return
            except Exception as exc:
                self.respond(400,{"error":str(exc)[:2000]})
        def do_POST(self):
            if not self.safe_host() or self.headers.get("X-Studio-Token")!=token:
                return self.respond(403,{"error":"Локальный доступ"})
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0<length<=MAX_JSON:
                    raise ValueError("Недопустимый размер запроса")
                body=json.loads(self.rfile.read(length))
                if not isinstance(body,dict):
                    raise ValueError("Неверный JSON")
                path=urlsplit(self.path).path
                if path in ("/api/privacy/setup","/api/privacy/unlock"):
                    session=privacy.establish(body.get("pin"),setup=path.endswith("/setup"))
                    return self.respond(200,{"ok":True},extra={"Set-Cookie":privacy.cookie(session)})
                if path=="/api/privacy/lock":
                    privacy.revoke(self.headers.get("Cookie"))
                    return self.respond(200,{"ok":True},extra={"Set-Cookie":privacy.cookie("")})
                if path=="/api/director":
                    # Serialize the local director with all GPU jobs, including the managed Qwen service.
                    director.request_data(body)
                    if not worker.operation_lock.acquire(blocking=False):
                        raise RuntimeError("Дождитесь окончания генерации")
                    try:
                        if any(j["state"] in {"queued","running"} for j in store.jobs()):
                            raise RuntimeError("Дождитесь окончания очереди генерации")
                        worker.services.ensure("qwen")
                        result=director.improve(settings,body,prompt_library)
                    finally:
                        try:
                            worker.services.stop_except()
                        finally:
                            worker.operation_lock.release()
                elif path=="/api/director/library":
                    result={"items":prompt_library.list()}
                elif path=="/api/director/save":
                    result=prompt_library.save(body)
                elif path=="/api/director/feedback":
                    result=prompt_library.feedback(body)
                elif path=="/api/h3":
                    result=h3.create(store,body)
                elif path=="/api/wardrobe":
                    result=photos.wardrobe(store,body)
                elif path=="/api/characters":
                    result=store.character(body)
                elif path=="/api/video-edits":
                    if body.get("private") and not self.unlocked():
                        raise PermissionError("Сначала разблокируйте библиотеку")
                    result=video_edits.create(store,body)
                elif path=="/api/photos":
                    if body.get("private") and not self.unlocked():
                        raise PermissionError("Сначала разблокируйте библиотеку")
                    result=photos.create(store,body)
                elif path=="/api/manual-video":
                    result=photos.manual_video(store,body)
                elif path=="/api/projects":
                    result=store.project(body)
                elif path=="/api/job":
                    if body["action"] in {"photo_render","video_edit"}:
                        self.check_private("photos" if body["action"]=="photo_render" else "edits",body["id"])
                    result={"job":store.enqueue(body["id"],body["action"],body.get("scene",""))}
                elif path=="/api/choose":
                    result=choose(store,body)
                elif path=="/api/cancel":
                    job=next((j for j in store.jobs() if j["id"]==body["job"]),None)
                    if job and job["action"] in {"photo_render","video_edit"}:
                        self.check_private("photos" if job["action"]=="photo_render" else "edits",job["project"])
                    store.cancel(body["job"])
                    result={"ok":True}
                elif path=="/api/scenes":
                    result=edit_scenes(store,body["id"],body)
                elif path=="/api/settings":
                    if any(j["state"] in {"queued","running"} for j in store.jobs()):
                        raise ValueError("Настройки нельзя менять во время генерации")
                    settings.save(body)
                    result={"ok":True}
                elif path=="/api/model-options":
                    result={}
                    engine=settings.data["engines"]["wan"]
                    for node,key in (("UNETLoader","unet_name"),("CLIPLoader","clip_name"),("VAELoader","vae_name")):
                        info=req(local(engine["url"])+"/object_info/"+node,timeout=15)
                        result[key]=info[node]["input"]["required"][key][0]
                else:
                    return self.respond(404,{"error":"Не найдено"})
                self.respond(200,result)
            except PermissionError as exc:
                self.respond(403,{"error":str(exc)})
            except Exception as exc:
                self.respond(400,{"error":str(exc)[:2000]})
    server=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    store=Store(settings)
    prompt_library=director.Library(store)
    worker=Pipeline(settings,store)
    return server,worker


def main():
    parser=argparse.ArgumentParser(description="AI Video Studio 3.0")
    parser.add_argument("--home")
    parser.add_argument("--port",type=int,default=8788)
    parser.add_argument("--no-browser",action="store_true")
    args=parser.parse_args()
    settings=Settings(args.home)
    server,worker=build_server(settings,args.port)
    worker.start()
    url=f"http://127.0.0.1:{server.server_port}/"
    print("AI Video Studio 3.0: "+url,flush=True)
    if not args.no_browser:
        threading.Timer(.5,lambda:webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        worker.shutdown()
        server.server_close()


if __name__=="__main__":
    main()
