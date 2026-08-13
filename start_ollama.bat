@echo off
title Ollama AMD GPU Engine
color 0B

set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not exist "%OLLAMA_EXE%" (
    where ollama >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] Ollama was not found. Install it from https://ollama.com/download
        pause
        exit /b 1
    )
    set "OLLAMA_EXE=ollama"
)

:: 1. Kill any existing 'hidden' Ollama processes
echo [STEP 1] Clearing background processes...
powershell -Command "Stop-Process -Name 'ollama*' -Force" 2>nul

:: 2. Set the AMD 'Trick' variables
set "HSA_OVERRIDE_GFX_VERSION=10.3.0"
set "OLLAMA_VULKAN=1"
set "OLLAMA_FLASH_ATTENTION=1"

:: 3. Start the server
echo [STEP 2] Starting GPU-Optimized Server...
echo ---------------------------------------
echo Keep this window OPEN to maintain GPU speed.
echo ---------------------------------------
"%OLLAMA_EXE%" serve

pause
