@echo off
setlocal
cd /d "%~dp0"
python -m PyInstaller --onefile --windowed --clean --name ttf2lff ^
  --exclude-module PySide6.QtWebEngineCore ^
  --exclude-module PySide6.QtWebEngineWidgets ^
  --exclude-module PySide6.QtQml ^
  --exclude-module PySide6.QtQuick ^
  --exclude-module PySide6.QtPdf ^
  --exclude-module PySide6.QtNetwork ^
  --exclude-module PySide6.QtMultimedia ^
  --exclude-module PySide6.QtOpenGL ^
  ttf2lff.py
echo.
echo Build finished: "%~dp0dist\ttf2lff.exe"
endlocal
