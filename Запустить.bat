@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ========================================================
echo   Zapusk: Sistema ucheta prodazh torgovoy organizatsii
echo ========================================================

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Sozdanie virtualnogo okruzheniya...
    python -m venv .venv >nul 2>&1
    if errorlevel 1 (
        py -m venv .venv >nul 2>&1
    )
    if not exist ".venv\Scripts\python.exe" (
        echo [OSHIBKA] Python ne nayden na kompyutere.
        echo Ustanovite Python s python.org i postavte galochku "Add Python to PATH".
        pause
        exit /b 1
    )
)

echo [2/3] Proverka i ustanovka zavisimostey...
".venv\Scripts\python.exe" -m pip install -r requirements.txt -q --disable-pip-version-check --timeout 10
if errorlevel 1 (
    echo Pereklyuchenie na rezervnyy indeks PyPI...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt -i https://pypi.org/simple -q --disable-pip-version-check
)

echo [3/3] Podgotovka bazy dannykh i zapusk servera...
".venv\Scripts\python.exe" seed_demo.py
start "" http://127.0.0.1:5000
".venv\Scripts\python.exe" app.py
pause

