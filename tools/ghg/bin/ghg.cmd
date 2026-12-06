@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem ghg shim for native Windows cmd.exe / PowerShell.
rem
rem Launcher only: probe a Python 3 interpreter and run ghg.py. Batch
rem cannot forward arbitrary argv to another program without cmd.exe
rem re-parsing quotes and metacharacters, so there is no ungated gh
rem fallback here -- if no Python 3 is usable the shim says so and
rem exits 70. Under Git Bash the POSIX shim keeps its fail-open
rem behaviour; on native Windows a gateway that silently degrades to a
rem re-parsed `gh %*` is a command-injection bug, not a fallback.

if not defined _GHG_SHIM_DEPTH set "_GHG_SHIM_DEPTH=0"
set /a _GHG_DEPTH_NUM=%_GHG_SHIM_DEPTH%+0 >nul 2>nul
if not defined _GHG_DEPTH_NUM set "_GHG_DEPTH_NUM=0"
set /a _GHG_NEXT_DEPTH=%_GHG_DEPTH_NUM%+1 >nul 2>nul
if %_GHG_DEPTH_NUM% GEQ 4 (
  echo ghg: refusing self-exec loop ^(depth %_GHG_DEPTH_NUM%^)>&2
  exit /b 127
)
set "_GHG_SHIM_DEPTH=%_GHG_NEXT_DEPTH%"

set "SHIM_DIR=%~dp0"
if "%SHIM_DIR:~-1%"=="\" set "SHIM_DIR=%SHIM_DIR:~0,-1%"
set "GHG_PY=%SHIM_DIR%\..\ghg.py"
if not defined GHG_STATE_DIR set "GHG_STATE_DIR=%USERPROFILE%\workspace\ghg-state"
if not exist "%GHG_STATE_DIR%" mkdir "%GHG_STATE_DIR%" >nul 2>nul

set "PY_BIN="
set "PY_ARGS="
set "PY_BROKEN=0"

if not defined GHG_PYTHON goto :try_py3
call :probe "%GHG_PYTHON%" ""
if "%_PROBE%"=="0" set "PY_BIN=%GHG_PYTHON%"
if "%_PROBE%"=="4" set "PY_BROKEN=1"
if defined PY_BIN goto :run_py

:try_py3
call :probe py "-3"
if "%_PROBE%"=="0" set "PY_BIN=py"
if "%_PROBE%"=="0" set "PY_ARGS=-3"
if defined PY_BIN goto :run_py

:try_python
call :probe python ""
if "%_PROBE%"=="0" set "PY_BIN=python"
if defined PY_BIN goto :run_py

:try_python3
call :probe python3 ""
if "%_PROBE%"=="0" set "PY_BIN=python3"
if defined PY_BIN goto :run_py

goto :no_python

:probe
rem %1 = interpreter command (quoted), %2 = extra args (e.g. -3).
rem Each -c program is ONE physical line: cmd.exe ends a quoted
rem argument at the first newline, so a multi-line program would be
rem parsed as batch commands instead of Python.
if "%~1"=="" exit /b 9
rem Reject a non-Python-3 interpreter before compiling, or a Python 2
rem would look like broken gateway source.
%1 %~2 -c "import sys; sys.exit(0 if sys.version_info[0]==3 else 3)" >nul 2>nul
if errorlevel 1 goto :probe_not_python3
%1 %~2 -c "import py_compile,sys; py_compile.compile(sys.argv[1],cfile=sys.argv[2],doraise=True)" "%GHG_PY%" "%GHG_STATE_DIR%\ghg.pyc" >nul 2>nul
if errorlevel 1 goto :probe_broken
set "_PROBE=0"
exit /b 0
:probe_not_python3
set "_PROBE=1"
exit /b 0
:probe_broken
set "_PROBE=4"
exit /b 0

:run_py
"%PY_BIN%" %PY_ARGS% "%GHG_PY%" %*
exit /b %ERRORLEVEL%

:no_python
rem Verb is asserted against a fixed set before it reaches a command
rem line: %1 is caller-controlled and echo/append would re-parse it.
set "_SAFEVERB=unknown"
if /I "%~1"=="run" set "_SAFEVERB=run"
if /I "%~1"=="watch" set "_SAFEVERB=watch"
if /I "%~1"=="check" set "_SAFEVERB=check"
if /I "%~1"=="status" set "_SAFEVERB=status"
if /I "%~1"=="prune" set "_SAFEVERB=prune"

if "%PY_BROKEN%"=="1" set "_WHY=ghg.py failed py_compile"
if not "%PY_BROKEN%"=="1" set "_WHY=no usable Python 3"

rem Trace with batch built-ins only: no argv, so nothing to leak.
(echo %DATE% %TIME% %_WHY%; fallback verb=%_SAFEVERB%)>>"%GHG_STATE_DIR%\fallback.log" 2>nul

echo ghg: %_WHY%. No command was executed.>&2
if "%PY_BROKEN%"=="1" echo ghg: fix ghg.py, or run the POSIX shim under Git Bash.>&2
if not "%PY_BROKEN%"=="1" echo ghg: install Python 3 or set GHG_PYTHON, or run the POSIX shim under Git Bash.>&2
exit /b 70
