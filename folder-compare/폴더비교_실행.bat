@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem Miniconda를 쓰고 있다면 photomanager 환경을 사용 (없으면 시스템 파이썬 사용)
if exist "%USERPROFILE%\miniconda3\Scripts\activate.bat" (
    call "%USERPROFILE%\miniconda3\Scripts\activate.bat"
    call conda activate photomanager 2>nul
)

where python >nul 2>nul
if errorlevel 1 (
    echo 파이썬을 찾을 수 없습니다. https://www.python.org 에서 설치해 주세요.
    pause
    exit /b 1
)

python -c "import PySide6" 2>nul
if errorlevel 1 (
    echo 처음 실행: 화면 라이브러리^(PySide6^)를 설치합니다. 1~2분 걸립니다...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo 설치에 실패했습니다.
        pause
        exit /b 1
    )
)

start "" pythonw main.py
