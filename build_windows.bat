@echo off
REM Construit clickshot.exe (Windows). A lancer SOUS Windows, Python 3.9+ installe.
python -m pip install --upgrade pip
python -m pip install pyinstaller pynput mss Pillow
python -m PyInstaller --onefile --noconsole --name clickshot ^
  --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 ^
  clickshot_gui.py
echo.
echo Termine. Binaire : dist\clickshot.exe
pause
