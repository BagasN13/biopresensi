@echo off
setlocal
cd /d "%~dp0backend"

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] Membuat virtual environment Python...
  python -m venv .venv
  if errorlevel 1 goto :error
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
  if errorlevel 1 goto :error
) else (
  echo [1/3] Virtual environment ditemukan.
  ".venv\Scripts\python.exe" -c "import pymysql, pygrabber, openpyxl" >nul 2>&1
  if errorlevel 1 (
    echo [1/3] Memasang dependensi Python yang baru...
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
    if errorlevel 1 goto :error
  )
)

if not exist ".env" (
  copy /Y ".env.example" ".env" >nul
  echo [info] backend\.env dibuat. Sesuaikan CAMERA_INDEX dan kredensial DB bila perlu.
)

if not exist "..\frontend\dist\index.html" (
  echo [2/3] Membangun frontend...
  pushd "..\frontend"
  call npm.cmd install --ignore-scripts
  if errorlevel 1 (popd & goto :error)
  call npm.cmd run build
  if errorlevel 1 (popd & goto :error)
  popd
) else (
  echo [2/3] Frontend sudah dibangun.
)

echo [3/3] Menjalankan server di http://127.0.0.1:5000
".venv\Scripts\python.exe" app.py
goto :eof

:error
echo.
echo Gagal menyiapkan proyek. Periksa pesan di atas.
exit /b 1
