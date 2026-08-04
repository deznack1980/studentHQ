@echo off
setlocal
title SportsModel HQ Launcher

set "SPORTSMODEL_DIR=C:\Dev\SportsModel"
set "SPORTSMODEL_PYTHON=C:\Users\dezna\AppData\Local\Programs\Python\Python314\python.exe"
set "SPORTSMODEL_HQ=https://sportsmodel-hq.deznack.chatgpt.site"

if not exist "%SPORTSMODEL_DIR%\daily_run.py" (
    echo SportsModel could not be found at:
    echo %SPORTSMODEL_DIR%
    echo.
    echo The launcher did not run anything.
    pause
    exit /b 1
)

if not exist "%SPORTSMODEL_PYTHON%" (
    where py >nul 2>&1
    if not errorlevel 1 (
        set "SPORTSMODEL_PYTHON=py"
    ) else (
        where python >nul 2>&1
        if errorlevel 1 (
            echo Python could not be found.
            echo Expected: %SPORTSMODEL_PYTHON%
            pause
            exit /b 1
        )
        set "SPORTSMODEL_PYTHON=python"
    )
)

echo Opening SportsModel HQ...
start "" "%SPORTSMODEL_HQ%"

echo.
echo Starting the SportsModel pipeline from:
echo %SPORTSMODEL_DIR%
echo.

pushd "%SPORTSMODEL_DIR%"
"%SPORTSMODEL_PYTHON%" daily_run.py --fetch-odds
set "SPORTSMODEL_EXIT=%ERRORLEVEL%"
popd

echo.
if not "%SPORTSMODEL_EXIT%"=="0" (
    echo SportsModel finished with error code %SPORTSMODEL_EXIT%.
    echo Review the output above and the latest file in C:\Dev\SportsModel\logs.
) else (
    echo SportsModel completed successfully.
)
echo.
pause

endlocal
exit /b %SPORTSMODEL_EXIT%
