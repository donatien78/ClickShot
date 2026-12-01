#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
clickshot.py — Capture d'écran horodatée à CHAQUE clic (souris ou trackpad),
pour documenter une acquisition à chaud sur machine vivante.

Multiplateforme : Windows, Linux (X11), macOS.
ChromeOS : NON pris en charge (système verrouillé, pas de hook global ni de
capture plein écran hors conteneur — voir le README).

IMPORTANT — ce n'est PAS un OS bootable. L'outil se LANCE depuis la clé USB
dans la session déjà ouverte (pour conserver l'accès au trousseau/Secure
Enclave de l'utilisateur). Il fonctionne de façon OUVERTE (fenêtre console
visible), pour un usage d'acquisition autorisé et tracé.

Dépendances : pip install pynput mss Pillow

Usage :
  python clickshot.py -o D:\\captures --operator "OPJ Donatien"
  python clickshot.py --selftest                 (teste permissions/capture)
Arrêt : Ctrl+C dans la console, ou la combinaison d'arrêt (par défaut
ctrl+alt+q).

Traçabilité : chaque capture est horodatée (ms), un journal events.csv note
coordonnées/bouton/fichier + SHA-256 de chaque image, et un manifest.json
résume la session (opérateur, poste, début/fin, nombre de captures, empreinte
du journal).
"""

import argparse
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


def fail(msg):
    print("ERREUR:", msg)
    sys.exit(1)


def lazy_imports():
    missing = []
    try:
        import mss  # noqa
    except Exception:
        missing.append("mss")
    try:
        from PIL import Image, ImageDraw  # noqa
    except Exception:
        missing.append("Pillow")
    try:
        from pynput import mouse, keyboard  # noqa
    except Exception:
        missing.append("pynput")
    if missing:
        fail("Modules manquants : " + ", ".join(missing)
             + "\nInstallez-les : pip install pynput mss Pillow")


def now_iso():
    return dt.datetime.now().astimezone().isoformat(timespec="milliseconds")


def stamp_for_name():
    return dt.datetime.now().strftime("%Y%m%d_%H%M%S_") + f"{dt.datetime.now().microsecond//1000:03d}"


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


class ClickShot:
    def __init__(self, args):
        self.args = args
        self.out = Path(args.output).expanduser().resolve()
        self.out.mkdir(parents=True, exist_ok=True)
        self.shots_dir = self.out / "captures"
        self.shots_dir.mkdir(exist_ok=True)
        self.csv_path = self.out / "events.csv"
        self.manifest_path = self.out / "manifest.json"
        self.q = queue.Queue()
        self.running = threading.Event()
        self.running.set()
        self.count = 0
        self.last_capture = 0.0
        self.csv_lock = threading.Lock()
        self._init_csv()

    def _init_csv(self):
        new = not self.csv_path.exists() or self.csv_path.stat().st_size == 0
        self.csv_file = open(self.csv_path, "a", newline="", encoding="utf-8")
        self.writer = csv.writer(self.csv_file, delimiter=";")
        if new:
            self.writer.writerow(["horodatage", "evenement", "bouton", "x", "y",
                                  "ecran", "fichier", "sha256", "largeur", "hauteur"])
            self.csv_file.flush()

    # ---- capture worker (mss doit vivre dans un seul thread) ----
    def worker(self):
        import mss
        from PIL import Image, ImageDraw
        with mss.mss() as sct:
            monitors = sct.monitors  # [0] = virtuel global, [1..] = écrans
            while True:
                item = self.q.get()
                if item is None:
                    break
                ts, button, x, y = item
                if self.args.delay > 0:
                    time.sleep(self.args.delay / 1000.0)

                # choisir l'écran sous le curseur, sinon le virtuel global
                target = monitors[0]
                idx = 0
                if self.args.mode == "cursor":
                    for i, m in enumerate(monitors[1:], start=1):
                        if (m["left"] <= x < m["left"] + m["width"]
                                and m["top"] <= y < m["top"] + m["height"]):
                            target = m
                            idx = i
                            break
                try:
                    raw = sct.grab(target)
                except Exception as e:
                    self._log(ts, "ERREUR_CAPTURE", button, x, y, idx, str(e), "", 0, 0)
                    continue
                img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

                if self.args.marker:
                    self._draw_marker(ImageDraw.Draw(img), img.size, target, x, y)

                name = f"clic_{stamp_for_name()}_{self.count+1:05d}.{self.args.format}"
                fpath = self.shots_dir / name
                if self.args.format == "jpeg":
                    img.save(fpath, "JPEG", quality=90)
                else:
                    img.save(fpath, "PNG")
                digest = sha256_bytes(fpath.read_bytes())
                self.count += 1
                self._log(ts, "clic", button, x, y, idx, name, digest, img.size[0], img.size[1])
                if self.count % 10 == 0:
                    print(f"  … {self.count} captures")

    def _draw_marker(self, draw, size, mon, x, y):
        # position du clic dans l'image (gère l'échelle Retina / HiDPI)
        sx = size[0] / mon["width"]
        sy = size[1] / mon["height"]
        px = int((x - mon["left"]) * sx)
        py = int((y - mon["top"]) * sy)
        r = max(10, int(size[0] * 0.012))
        for col, w in ((((0, 0, 0)), 5), (((255, 40, 40)), 2)):
            draw.line((px - r - 6, py, px + r + 6, py), fill=col, width=w)
            draw.line((px, py - r - 6, px, py + r + 6), fill=col, width=w)
            draw.ellipse((px - r, py - r, px + r, py + r), outline=col, width=w)

    def _log(self, ts, ev, button, x, y, idx, fname, digest, w, h):
        with self.csv_lock:
            self.writer.writerow([ts, ev, button, x, y, idx, fname, digest, w, h])
            self.csv_file.flush()

    # ---- écouteurs ----
    def on_click(self, x, y, button, pressed):
        if not self.running.is_set():
            return False
        want = (self.args.on in ("press", "both") and pressed) or \
               (self.args.on in ("release", "both") and not pressed)
        if not want:
            return
        t = time.time()
        if self.args.min_interval > 0 and (t - self.last_capture) * 1000 < self.args.min_interval:
            return
        self.last_capture = t
        self.q.put((now_iso(), str(button).replace("Button.", ""), int(x), int(y)))

    def run(self):
        from pynput import mouse, keyboard
        info = self._machine_info()
        self._write_manifest(info, final=False)
        print(f"clickshot — démarré à {info['debut']}")
        print(f"Sortie   : {self.out}")
        print(f"Poste    : {info['poste']}  ({info['os']})")
        print(f"Mode     : capture sur '{self.args.on}', écran '{self.args.mode}', "
              f"délai {self.args.delay} ms, marqueur {'oui' if self.args.marker else 'non'}")
        print(f"Arrêt    : Ctrl+C  ou  {self.args.stop_hotkey}\n")

        wt = threading.Thread(target=self.worker, daemon=True)
        wt.start()

        # hotkey d'arrêt
        try:
            hk = keyboard.GlobalHotKeys({self._hotkey_spec(): self.stop})
            hk.start()
        except Exception:
            hk = None

        ml = mouse.Listener(on_click=self.on_click)
        ml.start()
        try:
            while self.running.is_set():
                time.sleep(0.2)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()
            ml.stop()
            if hk:
                hk.stop()
            self.q.put(None)
            wt.join(timeout=5)
            self._finalize(info)

    def _hotkey_spec(self):
        # "ctrl+alt+q" -> "<ctrl>+<alt>+q"
        parts = []
        for p in self.args.stop_hotkey.lower().split("+"):
            p = p.strip()
            parts.append(f"<{p}>" if p in ("ctrl", "alt", "shift", "cmd", "win") else p)
        return "+".join(parts)

    def stop(self):
        if self.running.is_set():
            print("\nArrêt demandé…")
            self.running.clear()

    def _machine_info(self):
        return {
            "outil": "clickshot",
            "operateur": self.args.operator or "",
            "note": self.args.note or "",
            "poste": socket.gethostname(),
            "os": f"{platform.system()} {platform.release()} ({platform.machine()})",
            "utilisateur_session": os.environ.get("USER") or os.environ.get("USERNAME") or "",
            "debut": now_iso(),
        }

    def _write_manifest(self, info, final, extra=None):
        data = dict(info)
        if extra:
            data.update(extra)
        self.manifest_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _finalize(self, info):
        try:
            self.csv_file.flush()
            self.csv_file.close()
        except Exception:
            pass
        log_hash = sha256_bytes(self.csv_path.read_bytes()) if self.csv_path.exists() else ""
        self._write_manifest(info, final=True, extra={
            "fin": now_iso(),
            "captures": self.count,
            "journal": self.csv_path.name,
            "journal_sha256": log_hash,
            "dossier_captures": str(self.shots_dir),
        })
        print(f"\nTerminé : {self.count} capture(s).")
        print(f"Journal : {self.csv_path}")
        print(f"Manifest: {self.manifest_path}")
        print(f"SHA-256 du journal : {log_hash}")


def selftest(args):
    """Prend UNE capture immédiate (sans écouteur), pour vérifier les permissions."""
    import mss
    from PIL import Image
    out = Path(args.output).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    try:
        with mss.mss() as sct:
            raw = sct.grab(sct.monitors[0])
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            f = out / f"selftest_{stamp_for_name()}.png"
            img.save(f, "PNG")
        print(f"OK — capture de test écrite : {f} ({img.size[0]}x{img.size[1]})")
        print("Si l'image est noire sur macOS : autorisez l'app dans Réglages → "
              "Confidentialité et sécurité → Enregistrement de l'écran, puis relancez.")
    except Exception as e:
        print("ÉCHEC de la capture de test :", e)
        print("macOS : accordez 'Enregistrement de l'écran' ET 'Surveillance de la "
              "saisie' à l'application, puis relancez.")
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser(
        description="Capture d'écran à chaque clic (acquisition à chaud, usage autorisé).")
    ap.add_argument("-o", "--output", default=f"captures_{stamp_for_name()}",
                    help="Dossier de sortie (de préférence SUR la clé USB).")
    ap.add_argument("--mode", choices=["cursor", "all"], default="cursor",
                    help="cursor = écran sous le curseur ; all = tous les écrans (virtuel global).")
    ap.add_argument("--on", choices=["press", "release", "both"], default="press",
                    help="Capturer à l'appui, au relâchement, ou les deux.")
    ap.add_argument("--delay", type=int, default=120,
                    help="Délai (ms) après le clic avant la capture (laisse l'UI réagir).")
    ap.add_argument("--min-interval", type=int, default=0,
                    help="Intervalle minimal (ms) entre deux captures (anti-rafale).")
    ap.add_argument("--format", choices=["png", "jpeg"], default="png")
    ap.add_argument("--no-marker", dest="marker", action="store_false",
                    help="Ne pas dessiner le marqueur à l'endroit du clic.")
    ap.add_argument("--stop-hotkey", default="ctrl+alt+q",
                    help="Combinaison d'arrêt (ex. ctrl+alt+q).")
    ap.add_argument("--operator", default="", help="Nom de l'opérateur (manifest).")
    ap.add_argument("--note", default="", help="Note libre (manifest).")
    ap.add_argument("--selftest", action="store_true",
                    help="Prend une seule capture pour tester les permissions, puis quitte.")
    args = ap.parse_args()

    lazy_imports()
    if args.selftest:
        selftest(args)
        return
    ClickShot(args).run()


if __name__ == "__main__":
    main()
