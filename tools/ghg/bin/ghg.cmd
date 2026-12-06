@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem ghg shim for native Windows cmd.exe / PowerShell.
rem Mirrors bin/ghg: probe a Python 3 interpreter, run ghg.py, and
rem otherwise degrade per verb against the real gh. Batch cannot
rem reproduce the POSIX shim's argv redaction faithfully, so the
rem fallback trace records the verb only -- never argv.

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

goto :fallback

:probe
rem %1 = interpreter command (quoted), %2 = extra args (e.g. -3)
if "%~1"=="" exit /b 9
%1 %~2 -c "import py_compile,sys
try:
    py_compile.compile(sys.argv[1], cfile=sys.argv[2], doraise=True)
except py_compile.PyCompileError:
    sys.exit(4)
if sys.version_info[0] < 3:
    sys.exit(3)" "%GHG_PY%" "%GHG_STATE_DIR%\ghg.pyc" >nul 2>nul
set "_PROBE=%ERRORLEVEL%"
exit /b 0

:run_py
"%PY_BIN%" %PY_ARGS% "%GHG_PY%" %*
exit /b %ERRORLEVEL%

:fallback
set "VERB=%~1"
if "%PY_BROKEN%"=="1" set "_WHY=ghg.py failed py_compile"
if not "%PY_BROKEN%"=="1" set "_WHY=no usable Python 3"
call :log_fallback

if /I "%VERB%"=="run" goto :fallback_run
if /I "%VERB%"=="watch" goto :fallback_watch
if /I "%VERB%"=="check" goto :fallback_none
if /I "%VERB%"=="status" goto :fallback_none
echo ghg: ghg.py is broken; cannot dispatch verb '%VERB%'>&2
exit /b 70

:fallback_none
echo ghg: ghg.py is broken; '%VERB%' cannot run (nothing executed)>&2
exit /b 70

:fallback_run
call :find_real_gh
if not defined REAL_GH exit /b 127
set "RUN_ARGS="
shift
:fallback_run_strip
if "%~1"=="" goto :fallback_run_exec
if "%~1"=="--" goto :fallback_run_payload
shift
goto :fallback_run_strip
:fallback_run_payload
shift
:fallback_run_args
if "%~1"=="" goto :fallback_run_exec
set "RUN_ARGS=%RUN_ARGS% "%~1""
shift
goto :fallback_run_args
:fallback_run_exec
"%REAL_GH%" %RUN_ARGS%
exit /b %ERRORLEVEL%

:fallback_watch
call :find_real_gh
if not defined REAL_GH exit /b 127
set "REPO="
set "RUN_ID="
shift
:fallback_watch_args
if "%~1"=="" goto :fallback_watch_exec
if /I "%~1"=="--repo" goto :fallback_watch_repo
if /I "%~1"=="--run" goto :fallback_watch_run
shift
goto :fallback_watch_args
:fallback_watch_repo
set "REPO=%~2"
shift
shift
goto :fallback_watch_args
:fallback_watch_run
set "RUN_ID=%~2"
shift
shift
goto :fallback_watch_args
:fallback_watch_exec
echo ghg: WARNING ghg.py is broken; watch is DEGRADED to a single status read ^(no polling^)>&2
"%REAL_GH%" run view "%RUN_ID%" --repo "%REPO%"
exit /b %ERRORLEVEL%

:find_real_gh
set "REAL_GH="
if defined GHG_REAL_GH set "REAL_GH=%GHG_REAL_GH%"
if defined REAL_GH goto :find_real_gh_done
rem Skip our own shim and any gh that resolves back to it.
for /f "delims=" %%G in ('where gh 2^>nul') do if not defined REAL_GH if /I not "%%G"=="%SHIM_DIR%\ghg.cmd" if /I not "%%G"=="%~f0" set "REAL_GH=%%G"
if defined REAL_GH goto :find_real_gh_done
if exist "%ProgramFiles%\GitHub CLI\gh.exe" set "REAL_GH=%ProgramFiles%\GitHub CLI\gh.exe"
if defined REAL_GH goto :find_real_gh_done
if exist "%ProgramFiles(x86)%\GitHub CLI\gh.exe" set "REAL_GH=%ProgramFiles(x86)%\GitHub CLI\gh.exe"
if defined REAL_GH goto :find_real_gh_done
if exist "%LOCALAPPDATA%\Programs\GitHub CLI\gh.exe" set "REAL_GH=%LOCALAPPDATA%\Programs\GitHub CLI\gh.exe"
:find_real_gh_done
exit /b 0

:log_fallback
rem Verb-only trace: no argv, so no secret can leak. Best effort.
if defined PY_BIN "%PY_BIN%" %PY_ARGS% -c "import os,sys,time;p=os.path.join(os.environ['GHG_STATE_DIR'],'fallback.log');open(p,'a',encoding='utf-8',errors='backslashreplace').write('%d %s; fallback verb=%s\n'%(int(time.time()),sys.argv[1],sys.argv[2]))" "%_WHY%" "%VERB%" >nul 2>nul
if defined PY_BIN goto :log_fallback_done
where python >nul 2>nul
if errorlevel 1 goto :log_fallback_done
python -c "import os,sys,time;p=os.path.join(os.environ['GHG_STATE_DIR'],'fallback.log');open(p,'a',encoding='utf-8',errors='backslashreplace').write('%d %s; fallback verb=%s\n'%(int(time.time()),sys.argv[1],sys.argv[2]))" "%_WHY%" "%VERB%" >nul 2>nul
:log_fallback_done
exit /b 0
