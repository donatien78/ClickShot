#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
clickshot (GUI) — Capture d'écran horodatée à CHAQUE clic (souris/trackpad),
pour documenter une acquisition à chaud sur machine vivante.

Multiplateforme : Windows, Linux (X11), macOS. ChromeOS non pris en charge.
Ce n'est PAS un OS bootable : on le LANCE dans la session déjà ouverte.

Dépendances : pip install pynput mss Pillow   (tkinter est inclus avec Python)
"""

import csv
import datetime as dt
import hashlib
import json
import os
import platform
import queue
import socket
import sys
import threading
import time
from pathlib import Path

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

APP = "clickshot"


def now_iso():
    return dt.datetime.now().astimezone().isoformat(timespec="milliseconds")


def stamp():
    n = dt.datetime.now()
    return n.strftime("%Y%m%d_%H%M%S_") + f"{n.microsecond//1000:03d}"


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


# --------------------------------------------------------------------------
# Moteur de capture (threads) — communique avec la GUI par une file de messages
# --------------------------------------------------------------------------
class Engine:
    def __init__(self, opts, msgq):
        self.o = opts
        self.msgq = msgq           # file: ("log"|"count"|"status"|"done", payload)
        self.out = Path(opts["output"]).expanduser().resolve()
        self.shots = self.out / "captures"
        self.csv_path = self.out / "events.csv"
        self.manifest_path = self.out / "manifest.json"
        self.q = queue.Queue()
        self.running = threading.Event()
        self.count = 0
        self.last = 0.0
        self.csv_lock = threading.Lock()
        self._ml = None
        self._hk = None
        self._wt = None
        self.info = None

    def log(self, m):
        self.msgq.put(("log", m))

    def _init_csv(self):
        new = not self.csv_path.exists() or self.csv_path.stat().st_size == 0
        self.csv_file = open(self.csv_path, "a", newline="", encoding="utf-8")
        self.writer = csv.writer(self.csv_file, delimiter=";")
        if new:
            self.writer.writerow(["horodatage", "evenement", "bouton", "x", "y",
                                  "ecran", "fichier", "sha256", "largeur", "hauteur"])
            self.csv_file.flush()

    def start(self):
        from pynput import mouse, keyboard
        self.out.mkdir(parents=True, exist_ok=True)
        self.shots.mkdir(exist_ok=True)
        self._init_csv()
        self.running.set()
        self.info = self._machine_info()
        self._write_manifest(final=False)
        self._wt = threading.Thread(target=self._worker, daemon=True)
        self._wt.start()
        try:
            self._hk = keyboard.GlobalHotKeys({self._hotkey(): self.stop})
            self._hk.start()
        except Exception:
            self._hk = None
        self._ml = mouse.Listener(on_click=self._on_click)
        self._ml.start()
        self.log(f"Démarré — sortie : {self.out}")
        self.log(f"Poste {self.info['poste']} · {self.info['os']}")
        self.msgq.put(("status", "EN CAPTURE"))

    def _hotkey(self):
        parts = []
        for p in self.o["stop_hotkey"].lower().split("+"):
            p = p.strip()
            parts.append(f"<{p}>" if p in ("ctrl", "alt", "shift", "cmd", "win") else p)
        return "+".join(parts)

    def _on_click(self, x, y, button, pressed):
        if not self.running.is_set():
            return False
        on = self.o["on"]
        want = (on in ("press", "both") and pressed) or (on in ("release", "both") and not pressed)
        if not want:
            return
        t = time.time()
        if self.o["min_interval"] > 0 and (t - self.last) * 1000 < self.o["min_interval"]:
            return
        self.last = t
        self.q.put((now_iso(), str(button).replace("Button.", ""), int(x), int(y)))

    def _worker(self):
        import mss
        from PIL import Image, ImageDraw
        try:
            with mss.mss() as sct:
                monitors = sct.monitors
                while True:
                    item = self.q.get()
                    if item is None:
                        break
                    ts, button, x, y = item
                    if self.o["delay"] > 0:
                        time.sleep(self.o["delay"] / 1000.0)
                    target, idx = monitors[0], 0
                    if self.o["mode"] == "cursor":
                        for i, m in enumerate(monitors[1:], start=1):
                            if m["left"] <= x < m["left"]+m["width"] and m["top"] <= y < m["top"]+m["height"]:
                                target, idx = m, i
                                break
                    try:
                        raw = sct.grab(target)
                    except Exception as e:
                        self._row(ts, "ERREUR_CAPTURE", button, x, y, idx, str(e), "", 0, 0)
                        continue
                    img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
                    if self.o["marker"]:
                        self._marker(ImageDraw.Draw(img), img.size, target, x, y)
                    name = f"clic_{stamp()}_{self.count+1:05d}.{self.o['format']}"
                    fp = self.shots / name
                    img.save(fp, "JPEG", quality=90) if self.o["format"] == "jpeg" else img.save(fp, "PNG")
                    digest = sha256_bytes(fp.read_bytes())
                    self.count += 1
                    self._row(ts, "clic", button, x, y, idx, name, digest, img.size[0], img.size[1])
                    self.msgq.put(("count", self.count))
        except Exception as e:
            self.log(f"ERREUR worker : {e}")

    def _marker(self, draw, size, mon, x, y):
        sx, sy = size[0]/mon["width"], size[1]/mon["height"]
        px, py = int((x-mon["left"])*sx), int((y-mon["top"])*sy)
        r = max(10, int(size[0]*0.012))
        for col, w in (((0, 0, 0), 5), ((255, 40, 40), 2)):
            draw.line((px-r-6, py, px+r+6, py), fill=col, width=w)
            draw.line((px, py-r-6, px, py+r+6), fill=col, width=w)
            draw.ellipse((px-r, py-r, px+r, py+r), outline=col, width=w)

    def _row(self, *vals):
        with self.csv_lock:
            self.writer.writerow(vals)
            self.csv_file.flush()

    def _machine_info(self):
        return {"outil": APP, "operateur": self.o["operator"], "note": self.o["note"],
                "poste": socket.gethostname(),
                "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
                "utilisateur_session": os.environ.get("USER") or os.environ.get("USERNAME") or "",
                "debut": now_iso()}

    def _write_manifest(self, final, extra=None):
        d = dict(self.info or self._machine_info())
        if extra:
            d.update(extra)
        self.manifest_path.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")

    def stop(self):
        if not self.running.is_set():
            return
        self.running.clear()
        try:
            if self._ml:
                self._ml.stop()
            if self._hk:
                self._hk.stop()
        except Exception:
            pass
        self.q.put(None)
        if self._wt:
            self._wt.join(timeout=5)
        try:
            self.csv_file.flush()
            self.csv_file.close()
        except Exception:
            pass
        lh = sha256_bytes(self.csv_path.read_bytes()) if self.csv_path.exists() else ""
        self._write_manifest(final=True, extra={"fin": now_iso(), "captures": self.count,
                             "journal": self.csv_path.name, "journal_sha256": lh,
                             "dossier_captures": str(self.shots)})
        self.log(f"Terminé : {self.count} capture(s).")
        self.log(f"SHA-256 du journal : {lh}")
        self.msgq.put(("done", {"count": self.count, "hash": lh}))
        self.msgq.put(("status", "ARRÊTÉ"))


def run_selftest(output, msgq):
    try:
        import mss
        from PIL import Image
        out = Path(output).expanduser().resolve()
        out.mkdir(parents=True, exist_ok=True)
        with mss.mss() as sct:
            raw = sct.grab(sct.monitors[0])
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            f = out / f"selftest_{stamp()}.png"
            img.save(f, "PNG")
        msgq.put(("log", f"Test OK : {f.name} ({img.size[0]}x{img.size[1]})"))
        msgq.put(("log", "Si l'image est noire (macOS) : autorisez 'Enregistrement de l'écran'."))
    except Exception as e:
        msgq.put(("log", f"Échec du test : {e}"))
        msgq.put(("log", "macOS : accordez 'Enregistrement de l'écran' ET 'Surveillance de la saisie'."))


# --------------------------------------------------------------------------
# Interface graphique
# --------------------------------------------------------------------------
class GUI:
    def __init__(self, root):
        self.root = root
        self.msgq = queue.Queue()
        self.engine = None
        root.title("clickshot — capture à chaque clic")
        root.geometry("640x560")
        root.minsize(560, 500)
        self._build()
        self._deps_ok = self._check_deps()
        self.root.after(150, self._poll)

    def _check_deps(self):
        miss = []
        for mod in ("mss", "PIL", "pynput"):
            try:
                __import__(mod)
            except Exception:
                miss.append("Pillow" if mod == "PIL" else mod)
        if miss:
            self._log("Modules manquants : " + ", ".join(miss))
            self._log("Installez : pip install pynput mss Pillow")
            self.btn_start.config(state="disabled")
            self.btn_test.config(state="disabled")
            return False
        return True

    def _build(self):
        pad = {"padx": 6, "pady": 4}
        frm = ttk.Frame(self.root, padding=8)
        frm.pack(fill="both", expand=True)

        # Sortie
        fo = ttk.LabelFrame(frm, text="Dossier de sortie (de préférence SUR la clé USB)")
        fo.pack(fill="x", **pad)
        self.v_out = tk.StringVar(value=str(Path.cwd() / f"captures_{stamp()}"))
        ttk.Entry(fo, textvariable=self.v_out).pack(side="left", fill="x", expand=True, padx=6, pady=6)
        ttk.Button(fo, text="Parcourir…", command=self._browse).pack(side="left", padx=6)

        # Opérateur
        fop = ttk.Frame(frm)
        fop.pack(fill="x", **pad)
        ttk.Label(fop, text="Opérateur :").pack(side="left")
        self.v_op = tk.StringVar()
        ttk.Entry(fop, textvariable=self.v_op, width=28).pack(side="left", padx=6)
        ttk.Label(fop, text="Note :").pack(side="left")
        self.v_note = tk.StringVar()
        ttk.Entry(fop, textvariable=self.v_note).pack(side="left", fill="x", expand=True, padx=6)

        # Options
        fopt = ttk.LabelFrame(frm, text="Options")
        fopt.pack(fill="x", **pad)
        self.v_mode = tk.StringVar(value="cursor")
        self.v_on = tk.StringVar(value="press")
        self.v_delay = tk.IntVar(value=120)
        self.v_marker = tk.BooleanVar(value=True)
        self.v_fmt = tk.StringVar(value="png")
        r1 = ttk.Frame(fopt); r1.pack(fill="x", padx=6, pady=3)
        ttk.Label(r1, text="Écran :").pack(side="left")
        ttk.Radiobutton(r1, text="sous le curseur", variable=self.v_mode, value="cursor").pack(side="left")
        ttk.Radiobutton(r1, text="tous", variable=self.v_mode, value="all").pack(side="left", padx=6)
        ttk.Label(r1, text="   Capturer sur :").pack(side="left")
        ttk.Radiobutton(r1, text="appui", variable=self.v_on, value="press").pack(side="left")
        ttk.Radiobutton(r1, text="relâchement", variable=self.v_on, value="release").pack(side="left")
        ttk.Radiobutton(r1, text="les deux", variable=self.v_on, value="both").pack(side="left")
        r2 = ttk.Frame(fopt); r2.pack(fill="x", padx=6, pady=3)
        ttk.Label(r2, text="Délai après clic (ms) :").pack(side="left")
        ttk.Spinbox(r2, from_=0, to=2000, increment=20, textvariable=self.v_delay, width=6).pack(side="left", padx=6)
        ttk.Checkbutton(r2, text="Marqueur au clic", variable=self.v_marker).pack(side="left", padx=10)
        ttk.Label(r2, text="Format :").pack(side="left")
        ttk.Combobox(r2, textvariable=self.v_fmt, values=["png", "jpeg"], width=6, state="readonly").pack(side="left")

        # Actions
        fa = ttk.Frame(frm)
        fa.pack(fill="x", **pad)
        self.btn_test = ttk.Button(fa, text="Tester (1 capture)", command=self._selftest)
        self.btn_test.pack(side="left")
        self.btn_start = ttk.Button(fa, text="▶ Démarrer", command=self._start)
        self.btn_start.pack(side="left", padx=6)
        self.btn_stop = ttk.Button(fa, text="■ Arrêter", command=self._stop, state="disabled")
        self.btn_stop.pack(side="left")
        self.v_status = tk.StringVar(value="Prêt")
        ttk.Label(fa, textvariable=self.v_status, font=("TkDefaultFont", 10, "bold")).pack(side="right")
        self.v_count = tk.StringVar(value="0 capture")
        ttk.Label(fa, textvariable=self.v_count).pack(side="right", padx=10)

        # Journal
        fl = ttk.LabelFrame(frm, text="Journal")
        fl.pack(fill="both", expand=True, **pad)
        self.txt = tk.Text(fl, height=12, wrap="word")
        self.txt.pack(fill="both", expand=True, padx=4, pady=4)

        ttk.Label(frm, text="Arrêt aussi possible par Ctrl+Alt+Q. Captures écrites sur la clé, "
                  "pas sur le disque examiné.", foreground="#555").pack(fill="x", padx=6)
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    def _browse(self):
        d = filedialog.askdirectory(title="Dossier de sortie")
        if d:
            self.v_out.set(d)

    def _opts(self):
        return {"output": self.v_out.get().strip(), "operator": self.v_op.get().strip(),
                "note": self.v_note.get().strip(), "mode": self.v_mode.get(), "on": self.v_on.get(),
                "delay": int(self.v_delay.get()), "min_interval": 0, "format": self.v_fmt.get(),
                "marker": bool(self.v_marker.get()), "stop_hotkey": "ctrl+alt+q"}

    def _selftest(self):
        threading.Thread(target=run_selftest, args=(self.v_out.get().strip(), self.msgq), daemon=True).start()

    def _start(self):
        if self.engine:
            return
        if not self.v_out.get().strip():
            messagebox.showerror(APP, "Choisissez un dossier de sortie.")
            return
        self.engine = Engine(self._opts(), self.msgq)
        try:
            self.engine.start()
        except Exception as e:
            messagebox.showerror(APP, f"Échec du démarrage : {e}")
            self.engine = None
            return
        self.btn_start.config(state="disabled")
        self.btn_test.config(state="disabled")
        self.btn_stop.config(state="normal")

    def _stop(self):
        if self.engine:
            self.engine.stop()
            self.engine = None
        self.btn_start.config(state="normal")
        self.btn_test.config(state="normal")
        self.btn_stop.config(state="disabled")

    def _poll(self):
        try:
            while True:
                kind, payload = self.msgq.get_nowait()
                if kind == "log":
                    self._log(payload)
                elif kind == "count":
                    self.v_count.set(f"{payload} capture" + ("s" if payload > 1 else ""))
                elif kind == "status":
                    self.v_status.set(payload)
                elif kind == "done":
                    self._log(f"Session close : {payload['count']} capture(s).")
        except queue.Empty:
            pass
        self.root.after(150, self._poll)

    def _log(self, m):
        self.txt.insert("end", f"{dt.datetime.now().strftime('%H:%M:%S')}  {m}\n")
        self.txt.see("end")

    def _close(self):
        if self.engine:
            if not messagebox.askyesno(APP, "Une capture est en cours. Arrêter et quitter ?"):
                return
            self._stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    try:
        ttk.Style(root).theme_use("clam")
    except tk.TclError:
        pass
    GUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
