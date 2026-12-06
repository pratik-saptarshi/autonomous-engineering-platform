@echo off
setlocal EnableExtensions DisableDelayedExpansion

set "SHIM_DIR=%~dp0"
if "%SHIM_DIR:~-1%"=="\" set "SHIM_DIR=%SHIM_DIR:~0,-1%"
set "GHG_PY=%SHIM_DIR%\..\ghg.py"
if not defined GHG_STATE_DIR (
  set "GHG_STATE_DIR=%USERPROFILE%\workspace\ghg-state"
)

if not exist "%GHG_STATE_DIR%" mkdir "%GHG_STATE_DIR%" >nul 2>nul

set "_GHG_DEPTH=%_GHG_SHIM_DEPTH%"
if not defined _GHG_DEPTH set "_GHG_DEPTH=0"
set /a _GHG_NEXT_DEPTH=_GHG_DEPTH+1 >nul 2>nul
set "_GHG_SHIM_DEPTH=%_GHG_NEXT_DEPTH%"

set "PY_BIN="
if defined GHG_PYTHON (
  call :try_python "%GHG_PYTHON%"
  if not errorlevel 1 goto :run_py
)

call :try_python py -3
if not errorlevel 1 goto :run_py
call :try_python python
if not errorlevel 1 goto :run_py
call :try_python python3
if not errorlevel 1 goto :run_py

goto :fallback

:try_python
set "_CAND=%~1"
if "%_CAND%"=="" exit /b 9
%_CAND% -c "import py_compile,sys; (sys.version_info[0]>=3) or sys.exit(3); py_compile.compile(sys.argv[1], cfile=sys.argv[2], doraise=True)" "%GHG_PY%" "%GHG_STATE_DIR%\ghg.pyc" >nul 2>nul
set "_RC=%ERRORLEVEL%"
if "%_RC%"=="0" (
  set "PY_BIN=%_CAND%"
  exit /b 0
)
if "%_RC%"=="3" exit /b 3
if "%_RC%"=="1" (
  %_CAND% -c "import sys; sys.exit(0 if sys.version_info[0]>=3 else 9)" >nul 2>nul
  if "%ERRORLEVEL%"=="0" exit /b 4
)
exit /b %_RC%

:run_py
%PY_BIN% "%GHG_PY%" %*
exit /b %ERRORLEVEL%

:fallback
set "VERB=%~1"
set "REAL_GH="
if defined GHG_REAL_GH (
  set "REAL_GH=%GHG_REAL_GH%"
) else (
  for /f "delims=" %%G in ('where gh 2^>nul') do (
    if not defined REAL_GH (
      set "REAL_GH=%%G"
    )
  )
)
if not defined REAL_GH (
  if exist "%ProgramFiles%\GitHub CLI\gh.exe" set "REAL_GH=%ProgramFiles%\GitHub CLI\gh.exe"
)
if not defined REAL_GH (
  echo ghg: ghg.py is broken; cannot locate real gh>&2
  exit /b 127
)

REM Minimal redacted fallback log via python when available; otherwise skip logging.
if defined PY_BIN (
  %PY_BIN% -c "import os,time,sys; p=os.path.join(os.environ.get('GHG_STATE_DIR',os.path.expanduser('~/workspace/ghg-state')),'fallback.log'); open(p,'a',encoding='utf-8').write(str(int(time.time()))+' ghg.py failed py_compile; fallback verb='+sys.argv[1]+' argv=<redacted>\n')" "%VERB%" >nul 2>nul
) else (
  where python >nul 2>nul && python -c "import os,time,sys; p=os.path.join(os.environ.get('GHG_STATE_DIR',os.path.expanduser('~/workspace/ghg-state')),'fallback.log'); open(p,'a',encoding='utf-8').write(str(int(time.time()))+' ghg.py failed py_compile; fallback verb='+sys.argv[1]+' argv=<redacted>\n')" "%VERB%" >nul 2>nul
)

if /I "%VERB%"=="run" (
  shift
  :shift_run
  if "%~1"=="" goto :run_exec
  if "%~1"=="--" (
    shift
    goto :run_exec
  )
  shift
  goto :shift_run
  :run_exec
  "%REAL_GH%" %*
  exit /b %ERRORLEVEL%
)

if /I "%VERB%"=="watch" (
  set "REPO="
  set "RUN_ID="
  :watch_args
  if "%~1"=="" goto :watch_exec
  if /I "%~1"=="--repo" (
    set "REPO=%~2"
    shift
    shift
    goto :watch_args
  )
  if /I "%~1"=="--run" (
    set "RUN_ID=%~2"
    shift
    shift
    goto :watch_args
  )
  shift
  goto :watch_args
  :watch_exec
  echo ghg: WARNING ghg.py is broken; watch is DEGRADED to a single status read (no polling)>&2
  "%REAL_GH%" run view "%RUN_ID%" --repo "%REPO%"
  exit /b %ERRORLEVEL%
)

if /I "%VERB%"=="check" (
  echo ghg: ghg.py is broken; 'check' cannot run (nothing executed)>&2
  exit /b 70
)
if /I "%VERB%"=="status" (
  echo ghg: ghg.py is broken; 'status' cannot run (nothing executed)>&2
  exit /b 70
)

echo ghg: ghg.py is broken; cannot dispatch verb '%VERB%'>&2
exit /b 70
