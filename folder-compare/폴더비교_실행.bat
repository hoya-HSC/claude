@echo off
chcp 65001 >nul
cd /d "%~dp0"

call "%~dp0_find_python.bat"
if not "%PYOK%"=="1" (
    pause
    exit /b 1
)

python -c "import PySide6" 2>nul
if errorlevel 1 (
    echo 처음 실행: 화면 라이브러리^(PySide6^)를 설치합니다. 1~2분 걸립니다...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo [문제] PySide6 설치에 실패했습니다. 위의 메시지를 복사해서 알려 주세요.
        pause
        exit /b 1
    )
)

start "" pythonw main.py
