#!/usr/bin/env bash
# Construit l'exécutable clickshot sous macOS ou Linux.
# macOS : lancez-le sur un Mac Apple Silicon (M-series) pour un binaire arm64 natif (ex. M5).
set -e

PY="${PYTHON:-python3}"
"$PY" -m pip install --upgrade pip
"$PY" -m pip install pyinstaller pynput mss Pillow

OS="$(uname -s)"
if [ "$OS" = "Darwin" ]; then
  # macOS : produit une app fenêtrée (.app) + un binaire onefile
  "$PY" -m PyInstaller --onefile --windowed --name clickshot \
    --hidden-import pynput.keyboard._darwin --hidden-import pynput.mouse._darwin \
    clickshot_gui.py
  echo "Terminé (macOS). App : dist/clickshot.app   Binaire : dist/clickshot"
  echo "Arch : $(uname -m)  (pour le M5, construisez sur Apple Silicon = arm64)"
  echo "Au 1er lancement : autorisez 'Enregistrement de l'écran' + 'Surveillance de la saisie'."
else
  "$PY" -m PyInstaller --onefile --noconsole --name clickshot \
    --hidden-import pynput.keyboard._xorg --hidden-import pynput.mouse._xorg \
    clickshot_gui.py
  echo "Terminé (Linux). Binaire : dist/clickshot  (X11 requis ; Wayland non supporté)"
fi
