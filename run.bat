@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   R18 Studio  -  http://127.0.0.1:7871
echo   Ctrl+C 退出
echo ============================================
start "" http://127.0.0.1:7871
python server.py
pause
