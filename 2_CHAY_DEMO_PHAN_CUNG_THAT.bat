@echo off
chcp 65001 >nul
title PBL3 - DEMO PHAN CUNG THAT ESP32-C3 CAN-Wi-Fi
color 0B
cd /d "C:\DAIHOC\PBL3\sim"

echo =====================================================================
echo   PBL3: THIET KE MANG CAN CHO THIET BI IoT - NHOM 3
echo   CHE DO: THU THAP DU LIEU TU PHAN CUNG THAT ESP32-C3 (UDP 19555)
echo =====================================================================
echo.
echo [*] Dang giai phong cong 8050 khoi cac tien trinh cu...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8050.*LISTENING"') do taskkill /f /pid %%a >nul 2>nul
echo [*] Dang lang nghe goi tin UDP tu Gateway ESP32-C3...
echo [*] Trinh duyet se tu dong mo tai: http://127.0.0.1:8050
echo [*] Hay dam bao ESP32-C3 va Laptop ket noi cung mang Wi-Fi / Hotspot.
echo [*] Nhan Ctrl + C de tat server khi demo xong.
echo.

python live_dashboard.py --hardware
pause
