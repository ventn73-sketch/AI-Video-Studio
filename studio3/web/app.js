"use strict";
const $=(sel)=>document.querySelector(sel), $$=(sel)=>[...document.querySelectorAll(sel)];
const nativeWindow=new URLSearchParams(location.search).get("desktop")==="1";
const token=$('meta[name="studio-token"]').content;
let h3Signature="";
let manualVideoMode=false,photoSignature="",privateVisible=false,editsVisible=false,editsSignature="";
let state={},activeId=null,dirty=false,settingsLoaded=false,sceneDraft=[],lastProjectSignature="",lastCharacterSignature="";
function el(tag,text,cls){const x=document.createElement(tag);if(text!==undefined)x.textContent=text;if(cls)x.className=cls;return x}
function button(text,fn,cls){const x=el("button",text,cls);x.type="button";x.addEventListener("click",fn);return x}
function alertMsg(text,error=false){const x=$("#notice");x.textContent=text;x.className=error?"error":""}
async function api(path,body){const r=await fetch(path,body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json","X-Studio-Token":token},body:JSON.stringify(body)});const d=await r.json();if(!r.ok)throw Error(d.error||r.status);return d}
async function attempt(fn){try{await fn()}catch(e){alertMsg(e.message,true)}}
function page(id){$$(".page").forEach(x=>x.hidden=x.id!==id);$$(".nav").forEach(x=>x.classList.toggle("active",x.dataset.page===id))}
$$(".nav").forEach(x=>x.onclick=()=>page(x.dataset.page));
function media(group,id,name){return "/media/"+group+"/"+id+"/"+encodeURIComponent(name)}
function upload(file){return new Promise((resolve,reject)=>{if(!file)return resolve(null);if(file.size>30*1024*1024)return reject(Error("Файл больше 30 МиБ"));const reader=new FileReader();reader.onload=()=>resolve({name:file.name,data:reader.result.split(",")[1]});reader.onerror=reject;reader.readAsDataURL(file)})}
function setProject(id){if(dirty&&!confirm("Несохранённые изменения будут потеряны. Продолжить?"))return;activeId=id;dirty=false;lastProjectSignature="";page("project");renderProject()}
$("#newProject").onclick=()=>{manualVideoMode=false;setProject(null);$("#createProject").reset()};
$("#manualMode").onclick=()=>{manualVideoMode=true;renderProject()};
$("#filmMode").onclick=()=>{manualVideoMode=false;renderProject()};
$("#manualVideo").onsubmit=e=>{e.preventDefault();attempt(async()=>{
    const f=e.currentTarget;await checkUploads(f);
    const p=await api("/api/manual-video",{prompt:f.prompt.value,reference:await upload(f.reference.files[0]),
        engine:f.engine.value,duration:Number(f.duration.value),aspect:f.aspect.value});
    activeId=p.id;dirty=false;f.reset();lastProjectSignature="";await enqueue(p.id,"render");
})};
async function enqueue(id,action,scene=""){await api("/api/job",{id,action,scene});alertMsg("Задача добавлена в очередь.");await refresh()}
$("#createProject").onsubmit=e=>{e.preventDefault();attempt(async()=>{const f=e.currentTarget;
await checkUploads(f);const body={continuity:f.continuity.value,set_photo:f.cinema.checked?await upload(f.set_photo.files[0]):null,idea:f.idea.value,duration:Number(f.duration.value),engine:f.engine.value,aspect:f.aspect.value,cinema:f.cinema.checked,characters:[...f.characters.selectedOptions].map(x=>x.value),voice_description:f.voice_description.value,narration:f.narration.checked,music:f.music.checked,native_audio:f.native_audio.checked};
body.foley=await upload(f.foley.files[0]);body.music_file=await upload(f.music_file.files[0]);const p=await api("/api/projects",body);activeId=p.id;dirty=false;await enqueue(p.id,e.submitter.value)})};
$("#characterForm").onsubmit=e=>{e.preventDefault();attempt(async()=>{const f=e.currentTarget;await checkUploads(f);await api("/api/characters",{angle:await upload(f.angle.files[0]),profile:await upload(f.profile.files[0]),clear_angle:f.clear_angle.checked,clear_profile:f.clear_profile.checked,id:f.characterId.value||undefined,name:f.elements.namedItem("name").value,description:f.description.value,voice_description:f.voice_description.value,voice_consent:f.voice_consent.checked,photo:await upload(f.photo.files[0]),voice:await upload(f.voice.files[0])});f.reset();$("#characterEditTitle").textContent="";alertMsg("Персонаж сохранён.");await refresh()})};
$("#clearCharacter").onclick=()=>{$("#characterForm").reset();$("#characterEditTitle").textContent=""};
function editCharacter(c){const f=$("#characterForm");f.reset();f.characterId.value=c.id;
for(const key of angles)if(c[key])showPhoto($("#check-"+key),media("characters",c.id,c[key]),key);
$("#clearAngles").hidden=!(c.angle||c.profile);f.elements.namedItem("name").value=c.name;f.description.value=c.description;f.voice_description.value=c.voice_description;$("#characterEditTitle").textContent="Редактирование: "+c.name;f.scrollIntoView({behavior:"smooth"})}
async function refresh(){state=await api("/api/state");privateVisible=editsVisible=!!state.privacy?.unlocked;
if(!privateVisible){for(const d of $$('dialog[open][data-private="true"]'))d.close()}
$("#libraryLock").textContent=privateVisible?"Блокировать библиотеку":"Библиотека · PIN";
$("#revealPrivate").textContent=$("#revealEdits").textContent=privateVisible?"Заблокировать приватные":"Открыть приватные";
renderLists();renderPhotos();renderVideoEdits();renderH3();renderGallery();renderLoras();if(!dirty){const sig=JSON.stringify([state.projects.find(x=>x.id===activeId),state.jobs.filter(j=>j.project===activeId)]);if(sig!==lastProjectSignature){lastProjectSignature=sig;renderProject()}}if(!settingsLoaded){renderSettings();settingsLoaded=true}}
function renderLists(){const projects=$("#projects");projects.replaceChildren();for(const p of state.projects){projects.append(button(p.idea.slice(0,40),()=>setProject(p.id),"projectButton"))}
const cast=$("#cast"),sel=new Set([...cast.selectedOptions].map(o=>o.value));cast.replaceChildren();for(const c of state.characters){const o=new Option(c.name,c.id);o.selected=sel.has(c.id);cast.append(o)}
const photoCast=$("#photoCharacter"),chosen=photoCast.value;photoCast.replaceChildren(new Option("Без персонажа",""));for(const c of state.characters.filter(c=>c.photo)){photoCast.append(new Option(c.name+" · "+angles.filter(k=>c[k]).length+" фото",c.id))}photoCast.value=chosen;$("#photoReferenceConsent").hidden=!photoCast.value;
const cards=$("#characterList"),characterSignature=JSON.stringify(state.characters);if(characterSignature!==lastCharacterSignature){lastCharacterSignature=characterSignature;cards.replaceChildren();for(const c of state.characters){const card=el("div",undefined,"card");if(c.photo){const i=el("img");i.src=media("characters",c.id,c.photo);i.alt=c.name;card.append(i)}if(c.portrait&&c.portrait!==c.photo){const portrait=el("img");portrait.src=media("characters",c.id,c.portrait);portrait.alt="Сгенерированный портрет";card.append(portrait)}if(c.photo)card.append(el("small","Фото для кино · "+angles.filter(key=>c[key]).length+" из 3"));card.append(el("h2",c.name),el("p",c.description),el("small",c.voice?"Образец голоса сохранён":"Голос по описанию"),button("Редактировать",()=>editCharacter(c)),button("Сгенерировать портрет",()=>attempt(()=>enqueue(c.id,"portrait"))),button("Проверить голос",()=>attempt(()=>enqueue(c.id,"voice_preview"))));if(c.voice_preview){const audio=el("audio");audio.controls=true;audio.src=media("characters",c.id,c.voice_preview);card.append(audio)}cards.append(card)}}
const jobs=$("#jobs");jobs.replaceChildren();const statuses={queued:"В очереди",running:"Выполняется",completed:"Готово",failed:"Ошибка",interrupted:"Прервано",cancelled:"Отменено"};const acts={h3_render:"MiniMax H3",video_edit:"Видеоредактор",photo_render:"Фото",frame:"Вариант кадра",take:"Видеодубль",plan:"Раскадровка",render:"Генерация",auto:"Автофильм",export:"Монтаж",portrait:"Портрет",voice_preview:"Проба голоса"};for(const j of state.jobs){let line=el("div",undefined,"job"),left=el("div"),right=el("div");left.append(el("strong",acts[j.action]||j.action),el("p",j.action==="h3_render"?"Проект H3":j.action==="video_edit"?"Проект видеоредактора":state.photos?.some(p=>p.id===j.project)? "Проект фото" : state.projects.find(p=>p.id===j.project)?.idea||state.characters.find(c=>c.id===j.project)?.name||j.project),el("small",j.created_at));right.append(el("strong",statuses[j.state]||j.state));if(j.state==="queued")right.append(button("Отменить",()=>attempt(async()=>{await api("/api/cancel",{job:j.id});await refresh()})));if(j.error)right.append(el("p",(j.action==="photo_render"&&state.photos?.some(p=>p.id===j.project&&p.private)&&!privateVisible||j.action==="video_edit"&&state.edits?.some(p=>p.id===j.project&&p.private)&&!editsVisible)?"Подробности в приватной библиотеке":j.error,"error"));if(["failed","interrupted"].includes(j.state))right.append(button("Повторить",()=>attempt(()=>enqueue(j.project,j.action,j.scene))));line.append(left,right);jobs.append(line)}}
function renderProject(){const p=state.projects?.find(x=>x.id===activeId);$("#videoStart").hidden=!!p;$("#manualVideo").hidden=!!p||!manualVideoMode;$("#createProject").hidden=!!p||manualVideoMode;$("#editor").hidden=!p;
$("#filmMode").classList.toggle("primary",!manualVideoMode);$("#manualMode").classList.toggle("primary",manualVideoMode);if(!p)return;const active=state.jobs.some(j=>j.project===p.id&&["running","queued"].includes(j.state));const info=$("#projectInfo");info.replaceChildren(el("h2",p.idea),el("p",p.engine.toUpperCase()+" · "+p.duration+" сек · "+({new:"Новый",planning:"Планирование",keyframes:"Ключевые кадры FLUX",planned:"Раскадровка",video:"Видео",voice:"Озвучка",music:"Музыка",export:"Монтаж",completed:"Готово",failed:"Ошибка"}[p.state]||p.state)));if(p.continuity)info.append(el("p",p.continuity,"muted"));
if(p.cinema)info.append(el("p","Сравните первые кадры и выберите лучший перед генерацией движения. Новый вариант не заменяет выбранный автоматически.","muted"));
if(p.error)info.append(el("p",p.error,"error"));if(!p.scenes.length&&!active)info.append(button("Создать раскадровку",()=>attempt(()=>enqueue(p.id,"plan"))));
sceneDraft=p.scenes.map(s=>({...s,engine:s.engine||p.engine}));paintScenes(active);$("#saveScenes").disabled=active||!sceneDraft.length;$("#render").disabled=active||!sceneDraft.length;$("#export").disabled=active||!sceneDraft.length||sceneDraft.some(s=>!s.clip);
const preview=$("#preview");const existing=preview.querySelector("video");if(p.final&&(!existing||existing.dataset.file!==p.id+"/"+p.final)){preview.replaceChildren(el("h2","Готовый фильм"));let v=el("video");v.controls=true;v.src=media("projects",p.id,p.final);v.dataset.file=p.id+"/"+p.final;preview.append(v);let a=el("a","Скачать MP4");a.href=v.src;a.download="AI-Video-Studio.mp4";if(nativeWindow){preview.append(button("Открыть папку проекта",()=>attempt(async()=>{if(!window.pywebview?.api)throw Error("Нативное окно ещё загружается");await window.pywebview.api.open_project_folder(p.id)})))}else preview.append(a);if(p.qc){preview.append(el("p","QC: "+p.qc.width+"×"+p.qc.height+" · "+p.qc.duration_seconds+" с · "+p.qc.video_codec+"/"+p.qc.audio_codec+" · полный декод пройден"));if(p.qc.review_flags?.length)preview.append(el("p","Проверьте чёрные, неподвижные или тихие фрагменты.","error"));preview.append(el("p","Внешность и художественное качество: визуальная проверка."))}}else if(!p.final){preview.replaceChildren(el("h2","Предпросмотр"),el("p","Готовые сцены появятся в раскадровке."))}}
function paintScenes(active){const board=$("#storyboard"),timeline=$("#timeline");board.replaceChildren();timeline.replaceChildren();let start=0;for(const s of sceneDraft){const block=button(start+"–"+(start+Number(s.seconds))+" с · "+s.title,()=>document.getElementById("shot-"+s.id)?.scrollIntoView({behavior:"smooth"}),"timeline-block");block.style.flexGrow=String(Math.max(1,Number(s.seconds)));timeline.append(block);start+=Number(s.seconds)}sceneDraft.forEach((s,i)=>{const box=el("article",undefined,"shot");box.id="shot-"+s.id;box.append(el("h3",String(i+1).padStart(2,"0")+" · "+s.title));
if(s.shot)box.append(el("small",s.shot));const project=state.projects.find(p=>p.id===activeId);
if(project.cinema)variants(box,s,active);
else if(s.preview||s.keyframe){let pic=el("img");pic.src=media("projects",activeId,s.preview||s.keyframe);pic.alt=s.title;box.append(pic)}if(!project.cinema&&s.clip){const v=el("video");v.src=media("projects",activeId,s.clip);v.controls=true;v.preload="none";box.append(v)}
let fields=[["seconds","Секунд","number"],["prompt","Движение и промпт","textarea"],["voice","Озвучка","textarea"],["sfx","Звуковое оформление","textarea"]];if(project.cinema)fields.splice(1,0,["keyframe_prompt","Первый кадр FLUX","textarea"],["blocking","Кто где находится, взгляд и реквизит","textarea"]);for(const [field,label,type] of fields){const l=el("label",label);const x=el(type==="textarea"?"textarea":"input");if(type==="number"){x.type="number";x.min=2;x.max=8}x.value=s[field]??"";x.disabled=active;x.addEventListener("input",()=>{s[field]=type==="number"?Number(x.value):x.value;dirty=true});l.append(x);box.append(l)}
const engineLabel=el("label","Движок сцены"),engineSelect=el("select");for(const [v,t]of [["ltx","LTX-2.5"],["wan","WAN 2.2"]])engineSelect.append(new Option(t,v));engineSelect.value=s.engine;engineSelect.disabled=active;engineSelect.onchange=()=>{s.engine=engineSelect.value;dirty=true;paintScenes(active)};engineLabel.append(engineSelect);box.append(engineLabel);
if(project.cinema && s.engine==="ltx"){
  const label=el("label","Частота генерации LTX"),fps=el("select");
  fps.append(new Option("16 кадр/с · экономно","16"),new Option("24 кадр/с · больше памяти","24"));
  fps.value=String(s.fps||16);fps.disabled=active;
  fps.onchange=()=>{s.fps=Number(fps.value);dirty=true};
  label.append(fps);box.append(label);
}
if(project.cinema && project.set_photo){
  const label=el("label"),toggle=el("input");toggle.type="checkbox";toggle.checked=s.use_set!==false;toggle.disabled=active;
  toggle.onchange=()=>{s.use_set=toggle.checked;dirty=true;paintScenes(active)};
  label.append(toggle," Использовать фото локации");box.append(label);
}
if(project.cinema){
  const people=project.characters.filter(c=>s.character_ids.includes(c.id));
  const count=people.filter(c=>c.photo).length+(project.set_photo&&s.use_set!==false?1:0);
  if(count>4)box.append(el("p","Больше четырёх основных фото. Измените состав или отключите локацию.","warning"));
  const missing=people.filter(c=>!c.photo).map(c=>c.name);
  if(missing.length)box.append(el("p","Только по описанию · "+missing.join(", "),"warning"));
}
const castName=el("label","Персонажи в сцене"),castSelect=el("select");castSelect.multiple=true;castSelect.disabled=active;for(const c of state.projects.find(p=>p.id===activeId).characters){const option=new Option(c.name,c.id);option.selected=s.character_ids.includes(c.id);castSelect.append(option)}castSelect.onchange=()=>{s.character_ids=[...castSelect.selectedOptions].map(o=>o.value);dirty=true;paintScenes(active)};castName.append(castSelect);box.append(castName);
const controls=el("div",undefined,"row");for(const [title,delta]of [["←",-1],["→",1]]){const b=button(title,()=>{[sceneDraft[i],sceneDraft[i+delta]]=[sceneDraft[i+delta],sceneDraft[i]];dirty=true;paintScenes(active)});b.disabled=active||i+delta<0||i+delta>=sceneDraft.length;controls.append(b)}box.append(controls);board.append(box)})}
async function saveScenes(){if(!dirty)return;await api("/api/scenes",{id:activeId,scenes:sceneDraft});dirty=false;lastProjectSignature="";await refresh()}
$("#saveScenes").onclick=()=>attempt(async()=>{await saveScenes();alertMsg("Монтаж сохранён.")});
$("#render").onclick=()=>attempt(async()=>{await saveScenes();await enqueue(activeId,"render")});
$("#export").onclick=()=>attempt(async()=>{await saveScenes();await enqueue(activeId,"export")});
const labels={"wangp.root":"Отдельная папка WanGP на G:","wangp.python":"Python отдельного окружения WanGP","managed_services":"Автоматически запускать и освобождать локальные движки (штатные пути на G:)","qwen_url":"Qwen4 API","qwen_model":"Qwen4 ID (пусто — авто)","ace_url":"ACE-Step API","ffmpeg":"FFmpeg","ffprobe":"FFprobe","voxcpm_python":"Python VoxCPM2","voxcpm_model":"Модель VoxCPM2","engines.ltx.url":"LTX URL","engines.ltx.input":"LTX input","engines.ltx.output":"LTX output","engines.wan.url":"WAN URL","engines.wan.input":"WAN input","engines.wan.output":"WAN output","engines.wan.high":"WAN High Noise","engines.wan.low":"WAN Low Noise","engines.wan.clip":"WAN Text Encoder","engines.wan.vae":"WAN VAE","engines.wan.steps":"Шаги WAN","engines.wan.switch":"Переход High → Low","engines.wan.cfg":"CFG WAN","engines.wan.shift":"Shift WAN"};
function readKey(obj,key){return key.split(".").reduce((a,k)=>a[k],obj)}
function writeKey(obj,key,val){const arr=key.split("."),end=arr.pop();arr.reduce((o,k)=>o[k],obj)[end]=val}
function renderSettings(){const fields=$("#fields");fields.replaceChildren();for(const [key,title] of Object.entries(labels)){let l=el("label",title),input=el("input");input.name=key;input.value=readKey(state.settings,key);const val=readKey(state.settings,key);input.type=typeof val==="boolean"?"checkbox":typeof val==="number"?"number":"text";if(input.type==="checkbox")input.checked=val;if(input.type==="number")input.step="any";l.append(input);fields.append(l)}}
$("#settingsForm").onsubmit=e=>{e.preventDefault();attempt(async()=>{const data=structuredClone(state.settings);for(const x of $$("#fields input"))writeKey(data,x.name,x.type==="checkbox"?x.checked:x.type==="number"?Number(x.value):x.value);await api("/api/settings",data);await refresh();alertMsg("Настройки сохранены.")})};
$("#check").onclick=()=>attempt(async()=>{const flags=await api("/api/status");$("#services").replaceChildren(...Object.entries(flags).map(([k,v])=>el("p",k+": "+v)))});
$("#loadModels").onclick=()=>attempt(async()=>{const data=await api("/api/model-options",{});const wrap=$("#modelChoices");wrap.replaceChildren();for(const [key,title,values] of [["high","High Noise",data.unet_name],["low","Low Noise",data.unet_name],["clip","Text encoder",data.clip_name],["vae","VAE",data.vae_name]]){const l=el("label",title),sel=el("select");sel.append(new Option("Выберите файл",""));for(const v of values)sel.append(new Option(v,v));sel.onchange=()=>{$('#fields input[name="engines.wan.'+key+'"]').value=sel.value};l.append(sel);wrap.append(l)}});
const cinemaForm=$("#createProject"), personForm=$("#characterForm");
const angles=["photo","angle","profile"];
function cinemaFields(){$("#cinemaSetup").hidden=!cinemaForm.cinema.checked}
cinemaForm.cinema.onchange=cinemaFields;
cinemaForm.addEventListener("reset",()=>{$("#cinemaSetup").hidden=true});
function clearChecks(){
  for(const key of angles) $("#check-"+key).replaceChildren();
  $("#clearAngles").hidden=true;
  // A hidden input's value also acts as its default value on form reset.
  personForm.characterId.value="";
}
personForm.addEventListener("reset",clearChecks);
function showPhoto(host,src,title){
  const img=el("img");img.alt=title;img.src=src;host.replaceChildren(img);return img;
}
function inspectPhoto(img,host){
  if(!img.isConnected)return;
  const w=img.naturalWidth,h=img.naturalHeight,flags=[];
  if(Math.min(w,h)<512)flags.push("Короткая сторона меньше 512 пикселей");
  const canvas=el("canvas"), scale=Math.min(1,320/Math.max(w,h));
  canvas.width=Math.max(1,Math.round(w*scale));canvas.height=Math.max(1,Math.round(h*scale));
  const ctx=canvas.getContext("2d");
  ctx.drawImage(img,0,0,canvas.width,canvas.height);
  const rgb=ctx.getImageData(0,0,canvas.width,canvas.height).data;
  let dark=0,bright=0,edge=0;
  const luma=new Float32Array(rgb.length/4);
  for(let i=0;i<luma.length;i++){
    const n=4*i,y=.2126*rgb[n]+.7152*rgb[n+1]+.0722*rgb[n+2];luma[i]=y;
    if(y<20)dark++;if(y>238)bright++;
    if(i>=canvas.width && i%canvas.width)edge+=Math.abs(y-luma[i-1])+Math.abs(y-luma[i-canvas.width]);
  }
  if(dark/luma.length>.45)flags.push("Много тёмных участков");
  if(bright/luma.length>.45)flags.push("Много светлых участков");
  if(edge/luma.length<4)flags.push("Мало деталей, проверьте резкость");
  host.append(el("span",[w+"×"+h,...flags].join(" · "),flags.length?"warning":"muted"));
}
for(const key of angles){
  const field=personForm.elements[key],host=$("#check-"+key);
  field.onchange=()=>attempt(async()=>{
    const file=field.files[0];host.replaceChildren();if(!file)return;
    if(key==="photo")for(const other of ["angle","profile"]){
      if(!personForm.elements[other].files.length)$("#check-"+other).replaceChildren();
    }
    const data=await upload(file);if(field.files[0]!==file)return;
    const img=showPhoto(host,"data:"+file.type+";base64,"+data.data,key);
    try{await img.decode()}catch{if(img.isConnected)host.replaceChildren(el("span","Не удалось открыть фото","error"));return}
    inspectPhoto(img,host);
  });
}
async function checkUploads(form){
  const files=[...form.querySelectorAll("input[type=file]")].flatMap(x=>[...x.files]);
  if(files.reduce((sum,f)=>sum+f.size,0)>30*1024*1024)throw Error("Суммарный размер вложений формы больше 30 МиБ");
  for(const file of files.filter(f=>f.type.startsWith("image/"))){
    if(!/\.(jpe?g|webp|png)$/i.test(file.name))throw Error("Используйте JPEG, PNG или WebP");
    const data=await upload(file),img=el("img");img.src="data:"+file.type+";base64,"+data.data;
    try{await img.decode()}catch{throw Error("Не удалось прочитать "+file.name)}
  }
}
function renderPhotos(){
  const host=$("#photoList");
  const sig=JSON.stringify([privateVisible,state.photos,state.jobs.filter(j=>j.action==="photo_render")]);
  if(sig===photoSignature)return;
  photoSignature=sig;host.replaceChildren();
  const shown=(state.photos||[]).filter(p=>privateVisible||!p.private);
  if(!shown.length)host.append(el("p","Здесь появятся результаты.","muted"));
  for(const p of shown){
    const card=el("article",undefined,"card photoCard");
    card.append(el("h2",p.prompt.length>64?p.prompt.slice(0,64)+"…":p.prompt));
    if(p.engine==="sdxl")card.append(el("small","SDXL · "+(p.checkpoint||"")+(p.lora?" · LoRA "+p.lora_strength:"")));
    else card.append(el("small","FLUX.2 Klein 4B"));
    if(p.private)card.append(el("small","Приватный проект"));
    const results=el("div",undefined,"variants");
    for(const result of p.results){
      const tile=el("div",undefined,"variant");
      const src=media("photos",p.id,result.file);
      const img=el("img");img.src=src;img.alt="Результат";tile.append(img,el("small","Seed "+result.seed));
      tile.append(button("Просмотр",()=>{
        const modal=el("dialog"),full=el("img");modal.dataset.private=String(!!p.private);full.src=src;full.alt="Результат";
        modal.append(button("Закрыть",()=>modal.close()),full);
        modal.onclose=()=>modal.remove();document.body.append(modal);modal.showModal();
      }));
      if(nativeWindow&&!p.private){
        tile.append(button("Папка фото",()=>attempt(async()=>{
          if(!window.pywebview?.api)throw Error("Окно ещё загружается");
          await window.pywebview.api.open_photo_folder(p.id);
        })));
      }else if(!nativeWindow){
        const link=el("a","Скачать");link.href=src;link.download=result.file;tile.append(link);
      }
      results.append(tile);
    }
    card.append(results);
    if(p.refs.length){
      const d=el("details"),images=el("div",undefined,"variants");d.append(el("summary","Исходники · "+p.refs.length),images);
      for(const name of p.refs){const img=el("img");img.alt="Исходник";img.src=media("photos",p.id,name);images.append(img)}
      card.append(d);
    }
    const active=state.jobs.some(j=>j.project===p.id&&["running","queued"].includes(j.state));
    const label=active?"В очереди или выполняется":({completed:"Готово",failed:"Ошибка",new:"Новый",rendering:"Прервано"}[p.state]||p.state);
    card.append(el("p",label,"muted"));
    if(p.error)card.append(el("p",p.error,"error"));
    const retry=button(p.results.length?"Ещё вариант":"Запустить",()=>attempt(()=>enqueue(p.id,"photo_render")));
    retry.disabled=active;card.append(retry);host.append(card);
  }
}
function toggleLibrary(){return attempt(async()=>{
  if(state.privacy?.unlocked){await api("/api/privacy/lock",{});await refresh();return}
  const dialog=$("#libraryDialog"),f=$("#libraryForm");f.reset();
  const setup=!state.privacy?.configured;
  $("#libraryPrompt").textContent=setup?"Придумайте PIN для доступа к приватным проектам.":"Введите PIN. Доступ открывается на 15 минут.";
  $("#pinConfirmLabel").hidden=!setup;f.confirm.required=setup;dialog.showModal();
})}
$("#revealPrivate").onclick=toggleLibrary;
$("#libraryLock").onclick=toggleLibrary;
$("#cancelLibrary").onclick=()=>$("#libraryDialog").close();
$("#libraryForm").onsubmit=e=>{e.preventDefault();attempt(async()=>{
  const f=e.currentTarget,setup=!state.privacy?.configured;
  if(setup&&f.pin.value!==f.confirm.value)throw Error("PIN не совпадает");
  await api(setup?"/api/privacy/setup":"/api/privacy/unlock",{pin:f.pin.value});
  f.reset();$("#libraryDialog").close();await refresh();alertMsg("Библиотека разблокирована.")
})};
$("#libraryDialog").addEventListener("close",()=>$("#libraryForm").reset());
$("#wardrobeForm").onsubmit=e=>{e.preventDefault();attempt(async()=>{
  const f=e.currentTarget;await checkUploads(f);
  const p=await api("/api/wardrobe",{person:await upload(f.person.files[0]),garment:await upload(f.garment.files[0]),category:f.category.value,authorized:f.authorized.checked});
  f.reset();page("photos");await enqueue(p.id,"photo_render")
})};
$("#photoCharacter").onchange=()=>{$("#photoReferenceConsent").hidden=!$("#photoCharacter").value;$("#photoForm").reference_authorized.checked=false};
$("#photoForm").addEventListener("reset",()=>{$("#photoReferenceConsent").hidden=true});
$("#photoForm").onsubmit=e=>{e.preventDefault();attempt(async()=>{
  const f=e.currentTarget;await checkUploads(f);
  const character=state.characters.find(c=>c.id===f.character_id.value);
  if(character&&!f.reference_authorized.checked)throw Error("Подтвердите право на использование референсов персонажа");
  if(f.refs.files.length+(character?angles.filter(k=>character[k]).length:0)>4)throw Error("До четырёх референсов вместе с ракурсами персонажа");
  const refs=await Promise.all([...f.refs.files].map(upload));
  const p=await api("/api/photos",{prompt:f.prompt.value,aspect:f.aspect.value,engine:f.engine.value,
    private:f.elements.namedItem("private").checked,seed:f.seed.value===""?null:Number(f.seed.value),refs,character_id:f.character_id.value||null,reference_authorized:f.reference_authorized.checked,checkpoint:f.engine.value==="sdxl"?f.checkpoint.value:"",lora:f.engine.value==="sdxl"?f.lora.value:"",lora_strength:Number(f.lora_strength.value)});
  f.reset();await enqueue(p.id,"photo_render");
})};
function variants(box,scene,active){
  const pid=activeId;
  const run=(action)=>attempt(async()=>{
    await saveScenes();
    await enqueue(pid,action,scene.id);
  });
  for(const kind of ["frames","takes"]){
    const frames=kind==="frames",field=frames?"keyframe":"clip";
    const list=scene[kind]||[],group=el("div",undefined,"variants");
    if(!frames&&!scene.keyframe)continue;
    if(!list.length&&scene[field]){
      const current=el(frames?"img":"video");current.src=media("projects",pid,scene[field]);
      if(frames)current.alt="Первый кадр";else current.controls=true;
      box.append(current);
    }
    list.forEach((item,index)=>{
      const chosen=scene[field]===item[field];
      const tile=el("div",undefined,"variant"+(chosen?" selected":""));
      tile.append(el("strong",(frames?"Кадр ":"Дубль ")+(index+1)));
      const url=media("projects",pid,item[field]);
      if(frames){
        const link=button("",()=>{
          const modal=el("dialog"),full=el("img");full.src=url;full.alt="Полный кадр";
          modal.append(button("Закрыть",()=>modal.close()),full);
          modal.onclose=()=>modal.remove();document.body.append(modal);modal.showModal();
        },"expand");
        const img=el("img");img.src=url;img.alt="Первый кадр "+(index+1);
        link.append(img);tile.append(link);
      }else{
        const video=el("video");video.controls=true;video.src=url;video.preload="none";
        if(item.preview)video.poster=media("projects",pid,item.preview);tile.append(video);
      }
      if(item.seed!==undefined)tile.append(el("small",(item.fps?item.fps+" кадр/с · ":"")+"Seed "+item.seed));
      if(chosen)tile.append(el("strong","Выбран"));
      else{
        const select=button("Выбрать",()=>attempt(async()=>{
          if(dirty)throw Error("Сначала сохраните монтаж, затем выберите вариант.");
          await api("/api/choose",{id:pid,scene:scene.id,kind,index,file:item[field]});
          await refresh();
        }));
        select.disabled=active;tile.append(select);
      }
      group.append(tile);
    });
    box.append(group);
    const next=button(frames?(scene.keyframe?"Ещё один кадр":"Создать кадр"):(scene.clip?"Новый видеодубль":"Снять этот план"),()=>run(frames?"frame":"take"));
    next.disabled=active;box.append(next);
  }
  const frame=scene.frames?.find(t=>t.keyframe===scene.keyframe);
  if(frame?.roles?.length){
    const d=el("details");d.append(el("summary","Фото в кадре · "+frame.roles.length+" из 4"));
    frame.roles.forEach(role=>d.append(el("p",role.replace(/^Image /,"Фото ").replace("primary of ","анфас · ").replace("three-quarter view of ","три четверти · ").replace("side view of ","профиль · ").replace(". Match the same person, not an extra subject.","").replace("location, light and props only. Ignore any people in it.","локация, свет и предметы"))));box.append(d);
  }
}

attempt(refresh);setInterval(()=>attempt(refresh),2500);

const videoEditForm=$("#videoEditForm");
function editModeChanged(){
  const mode=videoEditForm.mode.value;
  $("#editReferenceLabel").hidden=mode==="night";
  videoEditForm.reference.required=mode!=="night";
  $("#editReferenceLabel").firstChild.textContent=mode==="actor"?"Фото вымышленного персонажа":"Фото нужной одежды";
  $("#editFictional").hidden=mode!=="actor";
  videoEditForm.fictional.required=mode==="actor";
}
videoEditForm.mode.onchange=editModeChanged;
editModeChanged();
videoEditForm.onsubmit=e=>{e.preventDefault();attempt(async()=>{
 const f=e.currentTarget;await checkUploads(f);
 const item=await api("/api/video-edits",{mode:f.mode.value,video:await upload(f.video.files[0]),
    reference:f.mode.value==="night"?null:await upload(f.reference.files[0]),
    authorized:f.authorized.checked,fictional:f.fictional.checked,private:f.private.checked,segment:f.trim.checked?{start:Number(f.trimStart.value),length:Number(f.trimLength.value)}:null});
 f.reset();editModeChanged();await enqueue(item.id,"video_edit");
})};
$("#revealEdits").onclick=toggleLibrary;
function renderVideoEdits(){
 const host=$("#editList"),list=state.edits||[],sig=JSON.stringify([editsVisible,list]);
 if(sig===editsSignature)return;
 editsSignature=sig;host.replaceChildren();
 for(const item of list){
  if(item.private&&!editsVisible)continue;
  const card=el("article",undefined,"card");
  card.append(el("h2",item.title),el("small",item.state==="completed"?"Требуется визуальная проверка":item.state));
  const src=el("video");src.controls=true;src.preload="none";src.src=media("edits",item.id,item.source);
  card.append(el("p","Исходник"),src);
  if(item.segment&&item.clip&&item.clip!==item.source){
    const clip=el("video");clip.controls=true;clip.preload="none";clip.src=media("edits",item.id,item.clip);
    card.append(el("p","Фрагмент · "+item.segment.start+"–"+(item.segment.start+item.segment.length).toFixed(1)+" с"),clip);
  }
  for(const r of item.results){
    const v=el("video");v.controls=true;v.preload="none";v.src=media("edits",item.id,r.file);
    card.append(el("p",r.engine+" · "+r.width+"×"+r.height),v);
  }
  if(item.error)card.append(el("p",item.error,"error"));
  card.append(button("Новый дубль",()=>attempt(()=>enqueue(item.id,"video_edit"))));
  host.append(card);
 }
 if(!host.children.length)host.append(el("p","Здесь появятся варианты видео.","muted"));
}

const h3Form=$("#h3Form");
function h3ModeChanged(){
 const fast=h3Form.mode.value==="fast";
 $("#h3RefLabel").firstChild.textContent=fast?"Референсы персонажа/локации · 1–3 фото":"Начальный и последний кадры (необязательно, до двух)";
 h3Form.refs.required=fast;
}
h3Form.mode.onchange=h3ModeChanged;
h3ModeChanged();
$("#h3PromptTemplate").onclick=()=>{
 const field=h3Form.prompt;
 if(field.value.includes("integrated_multimodal_description:")){field.focus();return}
 const original=field.value.trim();
 const template="subject_definitions:\n[Опишите персонажей, номер и роль каждого референса <Picture 1>, <Picture 2>. Не добавляйте несуществующие референсы.]\n\nintegrated_multimodal_description: [Shot 1] "+original+"\n[Уточните действие по времени, движение камеры, естественную мимику и свет.]\n\noverall_soundscape:\n[Звуки сцены, диалог при необходимости. Без музыки, если не нужна.]\n\nnon_diegetic_music:\n[Оригинальная музыка или None.]";
 if(template.length>field.maxLength){alertMsg("Промпт слишком длинный для шаблона.",true);return}
 field.value=template;field.focus();
};
h3Form.onsubmit=e=>{e.preventDefault();attempt(async()=>{
 const f=e.currentTarget;await checkUploads(f);
 const refs=await Promise.all([...f.refs.files].map(upload));
 const item=await api("/api/h3",{mode:f.mode.value,prompt:f.prompt.value,seconds:Number(f.seconds.value),seed:f.seed.value===""?null:Number(f.seed.value),portrait:f.aspect.value==="portrait",refs,authorized:f.authorized.checked,synthetic_notice:f.synthetic_notice.checked});
 f.reset();h3ModeChanged();await enqueue(item.id,"h3_render");
})};
function renderH3(){
 const host=$("#h3List"),list=state.h3||[],sig=JSON.stringify([list,state.jobs.filter(j=>j.action==="h3_render")]);
 if(sig===h3Signature)return;h3Signature=sig;host.replaceChildren();
 for(const item of list){
  const card=el("article",undefined,"card");card.append(el("h2",item.title),el("p",item.prompt),el("small",item.state==="completed"?"Готово · ИИ-генерация":item.state));
  if(item.error)card.append(el("p",item.error,"error"));
  for(const r of item.results){
   const v=el("video");v.controls=true;v.preload="none";v.src=media("h3",item.id,r.file);
   card.append(v,el("p",r.width+"×"+r.height+" · "+r.duration.toFixed(2)+" сек · Seed "+r.seed));
   if(nativeWindow){card.append(button("Папка результата",()=>attempt(async()=>{await window.pywebview.api.open_h3_folder(item.id)})))}
   else{const a=el("a","Скачать MP4");a.href=v.src;a.download=r.file;card.append(a)}
  }
  const active=state.jobs.some(j=>j.project===item.id&&["queued","running"].includes(j.state));
  const retry=button("Новый дубль",()=>attempt(()=>enqueue(item.id,"h3_render")));retry.disabled=active;card.append(retry);host.append(card);
 }
 if(!host.children.length)host.append(el("p","Здесь будут сохраняться готовые дубли H3.","muted"));
}

// Text-only prompt assistance: the existing editable prompt is never replaced automatically.
function installDirector(host, form, getData){
  const box=el("details"), bar=el("div",undefined,"row"), previous=el("select"), status=el("p","","muted");
  const suggestion=el("textarea"), feedback=el("textarea"), reviewNotes=el("textarea"), rating=el("select");
  let saved=null,list=[],last=null,busy=false;
  box.append(el("summary","AI-режиссёр Qwen4 · улучшить промпт"));
  box.append(el("p","Только локальный Qwen4. Фото не передаются. Полученный текст можно проверить, отредактировать и применить вручную.","muted"));
  feedback.rows=2;feedback.maxLength=700;feedback.placeholder="Например: кот не падает, знак падает после контакта";
  const label=el("label","Замечания к предыдущему дублю");label.append(feedback);box.append(label);
  const old=el("label","Удачный промпт / обратная связь");old.append(previous);box.append(old);
  const reload=button("Обновить библиотеку",()=>attempt(load));
  const useOld=button("Взять сохранённый текст",()=>attempt(async()=>{
    const item=list.find(x=>x.id===previous.value);
    if(!item)throw Error("Выберите сохранённый промпт");
    suggestion.value=item.prompt;last=item;saved=item.id;status.textContent="Выбран сохранённый текст. Проверьте длительность и референсы.";
  }));
  function currentProfile(){return getData().profile}
  async function load(){
    const profile=currentProfile();
    list=(await api("/api/director/library",{})).items.filter(x=>x.profile===profile);
    const chosen=previous.value;previous.replaceChildren(new Option("Не использовать историю",""));
    for(const item of list)previous.append(new Option((item.rating?item.rating+"/5 · ":"")+item.idea.slice(0,65)+" · "+item.seconds+" с",item.id));
    if(list.some(x=>x.id===chosen))previous.value=chosen;
  }
  const generate=button("Улучшить через Qwen4",()=>attempt(async()=>{
    if(busy)return;
    const data={...getData(),idea:form.prompt.value,feedback:feedback.value,prior_id:previous.value||null};
    if(!data.idea.trim())throw Error("Сначала опишите сцену");
    busy=true;generate.disabled=true;status.textContent="Режиссёр готовит промпт… Не запускайте видео одновременно.";
    try{
      const answer=await api("/api/director",data);
      suggestion.value=answer.prompt;saved=null;last=answer.request;
      status.textContent="Готово: "+answer.model+". "+(answer.attempts===2?"После автоматической коррекции. ":"")+(answer.warning||"Проверьте события, внешность и звук.");
    }finally{busy=false;generate.disabled=false}
  }),"primary");
  bar.append(generate,reload,useOld);box.append(bar,status);
  suggestion.rows=10;suggestion.maxLength=6000;suggestion.addEventListener("input",()=>{saved=null});const suggestedLabel=el("label","Предложение режиссёра (можно редактировать)");suggestedLabel.append(suggestion);box.append(suggestedLabel);
  const apply=button("Применить к видео",()=>attempt(async()=>{
    if(!suggestion.value.trim())throw Error("Сначала подготовьте промпт");
    if(last && (last.profile!==currentProfile()||last.seconds!==getData().seconds||last.refs!==getData().refs||last.aspect!==getData().aspect))
      throw Error("Настройки модели, длительности или референсов изменились. Подготовьте новый вариант.");
    form.prompt.value=suggestion.value;form.prompt.focus();
    alertMsg("Промпт применён. Видео запускается только по отдельной кнопке.");
  }));
  const save=button("Сохранить в библиотеку",()=>attempt(async()=>{
    if(!last||!suggestion.value.trim())throw Error("Сначала подготовьте промпт");
    const item=await api("/api/director/save",{...last,prompt:suggestion.value});
    saved=item.id;await load();previous.value=saved;alertMsg("Промпт сохранён локально.");
  }));
  const actions=el("div",undefined,"row");actions.append(apply,save);box.append(actions);
  for(let i=1;i<=5;i++)rating.append(new Option(String(i)+" / 5",String(i)));
  rating.value="5";reviewNotes.rows=2;reviewNotes.maxLength=700;reviewNotes.placeholder="Что действительно получилось или нет в готовом видео";
  const reviewLabel=el("label","Оценка после просмотра ролика");reviewLabel.append(rating,reviewNotes);
  box.append(reviewLabel,button("Сохранить оценку",()=>attempt(async()=>{
    const id=saved||previous.value;if(!id)throw Error("Сначала сохраните или выберите проверенный промпт");
    await api("/api/director/feedback",{id,rating:Number(rating.value),notes:reviewNotes.value});
    await load();previous.value=id;alertMsg("Оценка сохранена. Можно использовать её в следующем промпте.");
  })));
  box.addEventListener("toggle",()=>{if(box.open)attempt(load)});
  form.addEventListener("reset",()=>{suggestion.value="";feedback.value="";reviewNotes.value="";last=null;saved=null;status.textContent="";box.open=false;previous.replaceChildren(new Option("Не использовать историю",""))});
  host.append(box);
}
installDirector($("#h3Director"),h3Form,()=>({
  profile:h3Form.mode.value==="fast"?"h3-fast":"h3-quality",
  seconds:Number(h3Form.seconds.value), refs:h3Form.refs.files.length,aspect:h3Form.aspect.value
}));
const manualDirectorForm=$("#manualVideo");
installDirector($("#manualDirector"),manualDirectorForm,()=>({
  profile:manualDirectorForm.engine.value,seconds:Number(manualDirectorForm.duration.value),
  refs:manualDirectorForm.reference.files.length,aspect:manualDirectorForm.aspect.value
}));

let gallerySignature="";
$("#gallerySearch").oninput=()=>renderGallery();
$("#galleryEngine").onchange=()=>renderGallery();
$("#galleryImport").hidden=!nativeWindow;
$("#galleryImport").onclick=()=>attempt(async()=>{
 if(!window.pywebview?.api)throw Error("Нативное окно ещё загружается");
 if(await window.pywebview.api.import_finished_video()){alertMsg("Готовый MP4 добавлен.");await refresh()}
});
function renderGallery(){
 const query=$("#gallerySearch").value.trim().toLowerCase(), engine=$("#galleryEngine").value;
 const list=(state.gallery||[]).filter(r=>(!engine||r.engine===engine)&&(!query||(r.title+" "+r.engine).toLowerCase().includes(query)));
 const sig=JSON.stringify([list,query,engine]);
 if(sig===gallerySignature)return;
 gallerySignature=sig;
 $("#galleryCount").textContent="Видео: "+list.length;
 const host=$("#galleryList");host.replaceChildren();
 for(const r of list){
  const card=el("article",undefined,"card gallery-card"), v=el("video");
  v.controls=true;v.preload="none";v.src=media(r.group,r.id,r.file);
  card.append(v,el("h2",r.title),el("small",[r.engine,r.duration?Number(r.duration).toFixed(1)+" с":"",r.width&&r.height?r.width+"×"+r.height:"",(r.bytes/1048576).toFixed(1)+" МБ"].filter(Boolean).join(" · ")));
  const row=el("div",undefined,"row");
  if(nativeWindow){
   row.append(button("Открыть папку",()=>attempt(async()=>{await window.pywebview.api.open_finished_folder(r.group,r.id,r.file)})));
   row.append(button("Сохранить MP4",()=>attempt(async()=>{if(await window.pywebview.api.save_finished_video(r.group,r.id,r.file))alertMsg("Видео сохранено.")}),"primary"));
  }else{const a=el("a","Скачать MP4");a.href=v.src;a.download=r.file;row.append(a)}
  card.append(row);host.append(card);
 }
 if(!list.length)host.append(el("p","Готовые видео появятся после генерации. Можно добавить уже созданный MP4.","muted"));
}

let loraSig="";
function sdxlMode(){
 const f=$("#photoForm"),sdxl=f.engine.value==="sdxl";
 $("#sdxlPhoto").hidden=!sdxl;
 f.refs.disabled=sdxl;f.character_id.disabled=sdxl;f.reference_authorized.disabled=sdxl;
 if(sdxl){f.refs.value="";f.character_id.value="";f.reference_authorized.checked=false;$("#photoReferenceConsent").hidden=true}
}
$("#photoForm").engine.onchange=sdxlMode;
$("#photoForm").addEventListener("reset",()=>setTimeout(sdxlMode,0));
$("#loraFamily").onchange=()=>renderLoras();
function renderLoras(){
 const family=$("#loraFamily").value, list=state.loras||[], models=state.sdxl_checkpoints||[];
 const signature=JSON.stringify([list,models,family]);if(signature===loraSig)return;loraSig=signature;
 const f=$("#photoForm"), cp=f.checkpoint.value, prev=f.lora.value;
 f.checkpoint.replaceChildren();for(const m of models){const o=new Option(m.name,m.id);o.disabled=!m.available;f.checkpoint.append(o)}if(models.some(m=>m.id===cp&&m.available))f.checkpoint.value=cp;
 f.lora.replaceChildren(new Option("Без адаптера",""));for(const r of list.filter(x=>x.engine==="sdxl")){const o=new Option(r.name,r.id);o.disabled=!r.usable;f.lora.append(o)}if(list.some(r=>r.id===prev&&r.usable))f.lora.value=prev;
 const host=$("#loraList");host.replaceChildren();
 for(const r of list.filter(x=>!family||x.family===family)){
  const card=el("article",undefined,"card");card.append(el("h2",r.name),el("small",r.family+" · "+r.file),el("p",!r.available?"Файл не найден":r.usable?"Доступен в SDXL · GPU-проверка при рендере":"Найден, пока не подключён к этому движку","muted"));
  if(r.usable)card.append(button("Использовать в фото",()=>{page("photos");f.engine.value=r.engine;sdxlMode();f.lora.value=r.id;f.lora_strength.value=r.strength},"primary"));
  host.append(card)
 }
 if(!host.children.length)host.append(el("p","Нет адаптеров этого семейства.","muted"));
}
