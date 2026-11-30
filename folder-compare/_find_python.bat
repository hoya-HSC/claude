@echo off
rem 다른 .bat 파일에서 call 로 불러 쓰는 도우미: 사용할 파이썬 환경을 찾아 활성화한다.
rem 성공하면 PYOK=1

set PYOK=0
set CONDA_ROOT=
for %%D in (
    "%USERPROFILE%\miniconda3"
    "%USERPROFILE%\anaconda3"
    "%LOCALAPPDATA%\miniconda3"
    "%LOCALAPPDATA%\anaconda3"
    "%PROGRAMDATA%\miniconda3"
    "%PROGRAMDATA%\anaconda3"
    "C:\miniconda3"
    "C:\anaconda3"
) do (
    if not defined CONDA_ROOT if exist "%%~D\Scripts\activate.bat" set "CONDA_ROOT=%%~D"
)

if defined CONDA_ROOT (
    echo Miniconda/Anaconda 발견: %CONDA_ROOT%
    call "%CONDA_ROOT%\Scripts\activate.bat"
    call conda activate photomanager 2>nul
    if errorlevel 1 echo photomanager 환경이 없어서 기본^(base^) 환경을 사용합니다.
)

rem Windows의 가짜 python^(Microsoft Store 바로가기^)이 아닌지 실제로 실행해서 확인
python -c "import sys; assert sys.version_info >= (3, 9)" >nul 2>nul
if errorlevel 1 (
    echo.
    echo [문제] 사용할 수 있는 파이썬을 찾지 못했습니다.
    echo  - Miniconda를 설치했다면 설치 위치를 알려 주세요.
    echo  - 설치하지 않았다면 https://www.python.org/downloads/ 에서 파이썬을 설치하세요.
    echo    설치 첫 화면에서 "Add python.exe to PATH" 를 꼭 체크하세요.
    exit /b 1
)
for /f "delims=" %%P in ('python -c "import sys; print(sys.executable)"') do echo 사용할 파이썬: %%P
set PYOK=1
exit /b 0
