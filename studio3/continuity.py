"""Shot references and non-destructive take selection. Only server-owned asset names."""
from __future__ import annotations

from .storage import ident

ANGLES = (("photo", "primary"), ("angle", "three-quarter view"), ("profile", "side view"))
MAX_REFS = 4


def cast_for(project, scene):
    lookup = {c["id"]: c for c in project["characters"]}
    ids = scene["character_ids"]
    if len(set(ids)) != len(ids) or any(key not in lookup for key in ids):
        raise ValueError("Проверьте список персонажей сцены")
    return [lookup[key] for key in ids]


def key_inputs(store, project, scene):
    """One slot per actor first, then the set, then alternate views in rounds."""
    cast = cast_for(project, scene)
    photos = [c for c in cast if c.get("photo")]
    use_set = scene.get("use_set", True) and project.get("set_photo")
    if len(photos) + bool(use_set) > MAX_REFS:
        raise ValueError("В кадре «" + scene["title"] + "» больше четырёх основных фото. "
                         "Отключите фото локации для этого плана или сократите состав.")
    refs, roles = [], []
    for field, view in ANGLES:
        for c in photos:
            if len(refs) == MAX_REFS or not c.get(field):
                continue
            path = store.asset("characters", c["id"], c[field])
            refs.append(path)
            roles.append(f"Image {len(refs)}: {view} of {c['name']}. "
                         "Match the same person, not an extra subject.")
        if field == "photo" and use_set:
            refs.append(store.asset("projects", project["id"], project["set_photo"]))
            roles.append(f"Image {len(refs)}: location, light and props only. Ignore any people in it.")
    subjects = [f"{c['name']}: {c['description']}" for c in cast]
    parts = ["Photorealistic live-action film still, realistic textures and physical lighting.",
             scene.get("keyframe_prompt") or scene["prompt"], project.get("continuity", ""),
             scene.get("blocking", ""), *subjects, *roles]
    if len(photos) > 1:
        parts.append("Keep each named face distinct. Do not blend their features or swap outfits.")
    return "\n".join(x for x in parts if x), refs, roles


def clear_motion(scene):
    scene.update(clip="", preview="", takes=[], motion_by_frame={})


def clear_frame(scene):
    clear_motion(scene)
    scene.update(keyframe="", frames=[])


def invalidate_export(project):
    project.update(final="", state="planned", error="")
    project.pop("qc", None)


def find_scene(project, scene_id):
    ident(scene_id)
    for scene in project["scenes"]:
        if scene["id"] == scene_id:
            return scene
    raise ValueError("Сцена не принадлежит проекту")


def options(scene, kind):
    field = "keyframe" if kind == "frames" else "clip"
    choices = list(scene.get(kind, []))
    selected = scene.get(field)
    if selected and not any(t[field] == selected for t in choices):
        # Projects created before take history used one fixed filename.
        choices.insert(0, {field: selected, "preview": scene.get("preview", "")})
    return choices


def choose(store, body):
    pid = ident(body["id"])
    if store.active(pid):
        raise ValueError("Дождитесь завершения задачи")
    project = store.get("projects", pid)
    scene = find_scene(project, body["scene"])
    kind, index = body["kind"], body["index"]
    if kind not in ("frames", "takes"):
        raise ValueError("Неизвестный вид дубля")
    choices = options(scene, kind)
    if type(index) is not int or not 0 <= index < len(choices):
        raise ValueError("Дубль недоступен")
    choice = choices[index]
    field = "keyframe" if kind == "frames" else "clip"
    if choice[field] != body.get("file"):
        raise ValueError("Список дублей изменился. Обновите проект.")
    store.asset("projects", pid, choice[field])
    if scene.get(field) != choice[field]:
        if kind == "frames":
            saved = scene.setdefault("motion_by_frame", {})
            current = scene.get("keyframe")
            if current:
                saved[current] = {k: scene.get(k, default) for k, default in
                                  (("clip", ""), ("preview", ""), ("takes", []))}
            previous = saved.pop(choice[field], {})
            scene.update(clip=previous.get("clip", ""), preview=previous.get("preview", ""),
                         takes=previous.get("takes", []))
        else:
            scene["preview"] = choice["preview"]
        scene[field] = choice[field]
        invalidate_export(project)
        store.save("projects", project)
    return project
