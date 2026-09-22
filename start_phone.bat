@echo off
chcp 65001 > nul
title Melody Phone Remote
cd /d "%~dp0"
echo ===================================================
echo Starting Melody Phone Bridge...
echo ===================================================
python phone_server.py
pause
