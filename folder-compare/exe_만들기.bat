@echo off
chcp 65001 >nul
cd /d "%~dp0"

if exist "%USERPROFILE%\miniconda3\Scripts\activate.bat" (
    call "%USERPROFILE%\miniconda3\Scripts\activate.bat"
    call conda activate photomanager 2>nul
)

echo 필요한 도구를 설치합니다...
python -m pip install -r requirements.txt pyinstaller
if errorlevel 1 goto fail

echo exe 파일을 만드는 중입니다. 몇 분 걸립니다...
python -m PyInstaller --noconfirm --onefile --windowed --name FolderCompare main.py
if errorlevel 1 goto fail

echo.
echo 완료: dist\FolderCompare.exe
echo 이 파일 하나만 원하는 곳(바탕화면 등)에 복사해서 쓰시면 됩니다.
explorer dist
pause
exit /b 0

:fail
echo 실패했습니다. 위의 오류 메시지를 확인해 주세요.
pause
exit /b 1
