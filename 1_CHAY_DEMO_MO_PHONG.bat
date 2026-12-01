@echo off
chcp 65001 >nul
title PBL3 - DEMO MO PHONG CAN-IoT LIVE DASHBOARD
color 0A
cd /d "C:\DAIHOC\PBL3\sim"

echo =====================================================================
echo   PBL3: THIET KE MANG CAN CHO THIET BI IoT - NHOM 3
echo   CHE DO: MO PHONG GIAI THUAT AAPQ VA XUNG DOT BUS REALTIME
echo =====================================================================
echo.
echo [*] Dang giai phong cong 8050 khoi cac tien trinh cu...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8050.*LISTENING"') do taskkill /f /pid %%a >nul 2>nul
echo [*] Dang khoi dong Web Server va Bo mo phong CAN Gateway...
echo [*] Trinh duyet se tu dong mo tai: http://127.0.0.1:8050
echo [*] Nhan Ctrl + C de tat server khi demo xong.
echo.

python live_dashboard.py
pause
