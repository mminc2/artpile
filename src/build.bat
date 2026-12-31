@echo off
rem Rebuilds the program from source. Needs Python 3.11 or newer.
cd /d "%~dp0"
python -m venv "%TEMP%\artpile_build" || exit /b 1
"%TEMP%\artpile_build\Scripts\python" -m pip install -r requirements.txt || exit /b 1
"%TEMP%\artpile_build\Scripts\python" -m PyInstaller --noconfirm --onedir --windowed --name "Artpile" --contents-directory app --collect-data customtkinter --hidden-import PIL._tkinter_finder --icon "%~dp0icon.ico" --add-data "%~dp0icon.ico;." --distpath "%TEMP%\artpile_build\dist" --workpath "%TEMP%\artpile_build\work" --specpath "%TEMP%\artpile_build" app.py || exit /b 1
echo Done. The new program is in "%TEMP%\artpile_build\dist"
pause
