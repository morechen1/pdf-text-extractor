@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

echo ============================================
echo   PDF 文本提取工具 - Windows 构建脚本
echo ============================================
echo.

REM ── 1. 检查 Python ──────────────────────────
echo [1/5] 检查 Python ...
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python，请先安装 Python 3.10+
    echo        下载地址: https://www.python.org/downloads/
    echo        安装时务必勾选 "Add Python to PATH"
    pause
    exit /b 1
)
for /f "tokens=2 delims= " %%v in ('python --version 2^>^&1') do echo         Python %%v

REM ── 2. 创建虚拟环境并安装依赖 ──────────────
echo.
echo [2/5] 安装 Python 依赖 ...
python -m venv venv
call venv\Scripts\activate.bat
pip install -q -r requirements.txt
if errorlevel 1 (
    echo [错误] 依赖安装失败
    pause
    exit /b 1
)
echo         依赖安装完成

REM ── 3. 检测 Tesseract OCR ──────────────────
echo.
echo [3/5] 检测 Tesseract OCR ...

set TESS_INSTALLED=0
set TESS_DIR=

REM 检查常见安装位置
if exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
    set TESS_DIR=C:\Program Files\Tesseract-OCR
    set TESS_INSTALLED=1
)
if exist "C:\Program Files (x86)\Tesseract-OCR\tesseract.exe" (
    set TESS_DIR=C:\Program Files (x86)\Tesseract-OCR
    set TESS_INSTALLED=1
)

REM 检查 PATH 中的 tesseract
where tesseract >nul 2>&1
if errorlevel 1 (
    if !TESS_INSTALLED!==0 (
        echo.
        echo [警告] 未检测到 Tesseract OCR！
        echo.
        echo Tesseract 是 OCR 功能所必需的。请先安装:
        echo   1. 打开 https://github.com/UB-Mannheim/tesseract/wiki
        echo   2. 下载 tesseract-ocr-w64-setup-*.exe (64位)
        echo   3. 运行安装程序，务必勾选:
        echo      - Chinese (Simplified) 语言包
        echo      - English 语言包
        echo   4. 安装完成后重新运行本脚本
        echo.
        pause
        exit /b 1
    )
)

REM 如果 PATH 中有但上面没找到，尝试从 where 获取路径
if !TESS_INSTALLED!==0 (
    for /f "delims=" %%i in ('where tesseract 2^>nul') do (
        set TESS_DIR=%%~dpi
        set TESS_DIR=!TESS_DIR:~0,-1!
        set TESS_INSTALLED=1
    )
)

echo         Tesseract: !TESS_DIR!
tesseract --version 2>&1 | findstr /c:"tesseract"

REM 检查中文语言包
if not exist "!TESS_DIR!\tessdata\chi_sim.traineddata" (
    echo [警告] 未找到中文OCR语言包 chi_sim.traineddata
    echo         请重新运行 Tesseract 安装程序并勾选 Chinese (Simplified)
    echo         或手动下载 chi_sim.traineddata 放入 !TESS_DIR!\tessdata\
)

REM ── 4. 构建可执行文件 ──────────────────────
echo.
echo [4/5] 构建可执行文件 ...
pyinstaller --onedir ^
    --name "PDF文本提取" ^
    --hidden-import PIL.Image ^
    --hidden-import PIL ^
    --hidden-import pytesseract ^
    --clean ^
    --noconfirm ^
    extract.py

if errorlevel 1 (
    echo [错误] 构建失败
    pause
    exit /b 1
)
echo         构建完成

REM ── 5. 复制 Tesseract 到发布目录 ───────────
echo.
echo [5/5] 复制 Tesseract OCR 到发布目录 ...

set DIST_DIR=dist\PDF文本提取
set TESS_DEST=!DIST_DIR!\tesseract

if not exist "!DIST_DIR!" (
    echo [错误] 未找到构建输出目录 !DIST_DIR!
    pause
    exit /b 1
)

echo         正在复制 Tesseract 文件 ...
mkdir "!TESS_DEST!\tessdata" 2>nul

REM 复制 tesseract.exe
copy /Y "!TESS_DIR!\tesseract.exe" "!TESS_DEST!\" >nul

REM 复制依赖的 DLL
for %%f in (lept tiff png jpeg zlib zstd openjp2 gif webp sharpyuv bz2 lzma) do (
    if exist "!TESS_DIR!\*%%f*.dll" (
        copy /Y "!TESS_DIR!\*%%f*.dll" "!TESS_DEST!\" >nul 2>nul
    )
)

REM 复制语言包 (只复制需要的)
if exist "!TESS_DIR!\tessdata\chi_sim.traineddata" (
    copy /Y "!TESS_DIR!\tessdata\chi_sim.traineddata" "!TESS_DEST!\tessdata\" >nul
)
if exist "!TESS_DIR!\tessdata\eng.traineddata" (
    copy /Y "!TESS_DIR!\tessdata\eng.traineddata" "!TESS_DEST!\tessdata\" >nul
)

REM 如果系统tessdata没有中文包，从网络下载
if not exist "!TESS_DEST!\tessdata\chi_sim.traineddata" (
    echo         正在下载中文语言包 ...
    powershell -Command "Invoke-WebRequest -Uri 'https://github.com/tesseract-ocr/tessdata_fast/raw/main/chi_sim.traineddata' -OutFile '!TESS_DEST!\tessdata\chi_sim.traineddata'" 2>nul
    if errorlevel 1 (
        echo         [警告] 中文语言包下载失败，请手动放入 !TESS_DEST!\tessdata\
    )
)
if not exist "!TESS_DEST!\tessdata\eng.traineddata" (
    echo         正在下载英文语言包 ...
    powershell -Command "Invoke-WebRequest -Uri 'https://github.com/tesseract-ocr/tessdata_fast/raw/main/eng.traineddata' -OutFile '!TESS_DEST!\tessdata\eng.traineddata'" 2>nul
)

echo         发布目录准备完成

REM ── 完成 ───────────────────────────────────
echo.
echo ============================================
echo   构建完成！
echo   输出目录: !DIST_DIR!
echo.
echo   将 "PDF文本提取" 文件夹打包成 zip 即可分发。
echo ============================================
echo.

REM 清理构建临时文件
rmdir /s /q build 2>nul
del /q "PDF文本提取.spec" 2>nul

echo 按任意键退出...
pause >nul
