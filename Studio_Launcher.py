"""Small local GUI for the persistent AI Video Studio queue."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from pathlib import Path

from studio import job_store, runtime

ROOT = Path(__file__).resolve().parent


class StudioApp(tk.Tk):
    def __init__(self):
        super().__init__()
        job_store.recover_interrupted()
        self.title("AI Video Studio — локальная очередь")
        self.geometry("900x650")
        self.runner = None
        self._build()
        self.refresh()

    def _build(self):
        top = ttk.Frame(self, padding=12)
        top.pack(fill="both", expand=True)
        ttk.Label(top, text="Идея ролика").pack(anchor="w")
        self.idea = tk.Text(top, height=5, wrap="word")
        self.idea.pack(fill="x", pady=(4, 8))
        ttk.Label(top, text="Постоянные персонажи: внешность, одежда, характер (будет добавлено к каждой режиссёрской задаче)").pack(anchor="w")
        self.characters = tk.Text(top, height=3, wrap="word")
        self.characters.pack(fill="x", pady=(4, 8))
        row = ttk.Frame(top)
        row.pack(fill="x")
        ttk.Label(row, text="Голос").pack(side="left")
        self.profile = tk.StringVar(value="female")
        ttk.Combobox(row, textvariable=self.profile, values=("male", "male_emotional", "female"),
                     state="readonly", width=20).pack(side="left", padx=8)
        ttk.Label(row, text="Секунд на сцену").pack(side="left", padx=(10, 2))
        self.duration = tk.StringVar(value="4")
        ttk.Spinbox(row, from_=2, to=8, textvariable=self.duration, width=4).pack(side="left")
        ttk.Button(row, text="Сохранить персонажа", command=self.save_character).pack(side="left", padx=5)
        self.start_button = ttk.Button(row, text="Добавить и запустить", command=self.start_job)
        self.start_button.pack(side="left", padx=4)
        ttk.Button(row, text="Обновить очередь", command=self.refresh).pack(side="left", padx=4)
        audio = ttk.Frame(top)
        audio.pack(fill="x", pady=5)
        ttk.Label(audio, text="Music WAV").grid(row=0, column=0, sticky="w")
        self.music = tk.StringVar()
        ttk.Entry(audio, textvariable=self.music).grid(row=0, column=1, sticky="ew", padx=5)
        ttk.Button(audio, text="Обзор…", command=lambda: self.pick_audio(self.music)).grid(row=0, column=2)
        ttk.Label(audio, text="Foley WAV").grid(row=1, column=0, sticky="w")
        self.foley = tk.StringVar()
        ttk.Entry(audio, textvariable=self.foley).grid(row=1, column=1, sticky="ew", padx=5)
        ttk.Button(audio, text="Обзор…", command=lambda: self.pick_audio(self.foley)).grid(row=1, column=2)
        audio.columnconfigure(1, weight=1)
        self.status = ttk.Label(row, text="")
        self.status.pack(side="right")
        self.table = ttk.Treeview(top, columns=("status", "idea", "profile", "result"), show="headings", height=12)
        for key, title, width in (("status", "Состояние", 100), ("idea", "Идея", 420), ("profile", "Голос", 130), ("result", "Результат", 200)):
            self.table.heading(key, text=title)
            self.table.column(key, width=width, anchor="w")
        self.table.pack(fill="both", expand=True, pady=10)
        self.log = tk.Text(top, height=8, state="disabled", wrap="word")
        self.log.pack(fill="both")
        ttk.Label(top, text=f"Очередь и журналы: {ROOT / 'output' / 'jobs'}", foreground="#555").pack(anchor="w", pady=(8, 0))

    def refresh(self):
        for item in self.table.get_children():
            self.table.delete(item)
        for job in job_store.list_recent():
            self.table.insert("", "end", iid=job["id"], values=(job["status"], job["idea"][:100], job["profile"], job["result_path"] or ""))
        active = next((j for j in job_store.list_recent() if j["status"] == "running"), None)
        if active:
            log_path = Path(active["log_path"])
            if log_path.is_file():
                tail = "\n".join(log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-18:])
                self.log.configure(state="normal")
                self.log.delete("1.0", "end")
                self.log.insert("end", tail)
                self.log.see("end")
                self.log.configure(state="disabled")
        status = runtime.module_status()
        ready = ", ".join(k for k, v in status.items() if v["installed"])
        missing = ", ".join(k for k, v in status.items() if not v["installed"])
        self.status.configure(text=f"Готово: {ready}; недоступно: {missing}")
        self.after(1200, self.refresh)

    def start_job(self):
        idea = self.idea.get("1.0", "end").strip()
        character = self.characters.get("1.0", "end").strip()
        if not idea:
            messagebox.showerror("Нет идеи", "Введите идею ролика.")
            return
        py = sys.executable
        command = [py, str(ROOT / "AI_Video_Studio.py"), "--idea", idea, "--profile", self.profile.get(),
                   "--scene-seconds", self.duration.get(), "--yes"]
        if character:
            command += ["--character", character]
        for flag, value in (("--music", self.music.get().strip()), ("--foley", self.foley.get().strip())):
            if value:
                command += [flag, value]
        job = job_store.create(idea, self.profile.get(), command)
        if not self.runner or not self.runner.is_alive():
            self.runner = threading.Thread(target=self._drain_queue, daemon=True)
            self.runner.start()
        self.start_button.configure(state="normal")
        self.refresh()

    def _drain_queue(self):
        while True:
            job = job_store.next_queued()
            if not job:
                break
            self._run_job(job)
        self.after(0, self.refresh)

    def _run_job(self, job):
        log_path = Path(job["log_path"])
        job_store.update(job["id"], "running")
        env = os.environ.copy()
        env["STUDIO_JOB_ID"] = job["id"]
        try:
            with log_path.open("w", encoding="utf-8", errors="replace") as log:
                proc = subprocess.Popen(job["command"], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                code = proc.wait()
            content = log_path.read_text(encoding="utf-8", errors="replace")
            result = None
            if code == 0:
                for line in reversed(content.splitlines()):
                    if line.startswith("Готово: "):
                        result = line.removeprefix("Готово: ").strip()
                        break
            if code == 0 and result and Path(result).is_file() and Path(result).stat().st_size:
                job_store.update(job["id"], "completed", result)
            else:
                job_store.update(job["id"], "failed", error=f"process_exit={code}; проверьте {log_path}")
        except Exception as exc:
            job_store.update(job["id"], "failed", error=str(exc))

    def save_character(self):
        desc = self.characters.get("1.0", "end").strip()
        if not desc:
            messagebox.showerror("Пустое описание", "Введите постоянную внешность, одежду и характер персонажа.")
            return
        path = ROOT / "studio" / "characters.json"
        if not path.exists():
            shutil.copyfile(path.with_name("characters.example.json"), path)
        data = json.loads(path.read_text(encoding="utf-8"))
        cid = f"user_character_{len(data['characters']) + 1}"
        data["characters"].append({"id": cid, "name": desc.splitlines()[0][:80], "visual_identity": desc,
                                   "clothing": "", "personality": "", "voice_profile": self.profile.get(),
                                   "reference_images": [], "notes": "Создано из Studio Launcher"})
        backup = path.with_name(f"characters.json.{__import__('datetime').datetime.now():%Y%m%d_%H%M%S}.bak")
        shutil.copy2(path, backup)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        messagebox.showinfo("Персонаж сохранён", f"Профиль добавлен в {path}")

    def pick_audio(self, variable):
        from tkinter import filedialog
        path = filedialog.askopenfilename(initialdir=ROOT / "output", filetypes=(("Audio", "*.wav *.mp3 *.flac *.m4a"), ("All files", "*.*")))
        if path:
            variable.set(path)


if __name__ == "__main__":
    StudioApp().mainloop()
