@echo off
chcp 65001 >nul
cd /d "%~dp0"

REM 关闭占用 8000 端口的旧进程，避免旧代码继续服务
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8000 " ^| findstr "LISTENING"') do (
    taskkill /f /pid %%a >nul 2>&1
)

REM 启动服务（窗口保持可见，报错能直接看到）
start "word_notes_server" "%~dp0venv\Scripts\python.exe" -m uvicorn main:app --host 0.0.0.0 --port 8000

REM 轮询等待服务就绪（最多 30 秒），替代固定等待
echo 正在启动服务...
set /a n=0
:wait
timeout /t 1 /nobreak >nul
netstat -ano | findstr ":8000 " | findstr "LISTENING" >nul && goto ok
set /a n+=1
if %n% lss 30 goto wait

echo.
echo [启动失败] 30 秒内服务未就绪，请检查：
echo   1. MySQL 服务是否已启动（127.0.0.1:3306）
echo   2. .env 中 DATABASE_URL 配置是否正确
echo   3. word_notes_server 窗口里的报错信息
pause
exit /b 1

:ok
echo 服务已就绪，正在打开浏览器...
start "" http://127.0.0.1:8000/
