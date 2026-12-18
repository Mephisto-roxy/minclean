@echo off
setlocal
cd /d "%~dp0"
echo [1/3] 生成图标...
python tools\make_icon.py || goto :err
echo [2/3] 打包主程序...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "极简清理" ^
  --uac-admin ^
  --icon assets\minclean.ico ^
  --add-data "web;web" ^
  --add-data "rules;rules" ^
  --version-file packaging\version_info.txt ^
  --workpath build\_work_app ^
  --distpath dist ^
  app.py || goto :err
echo [3/3] 打包安装程序...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "极简清理-安装包" ^
  --icon assets\minclean.ico ^
  --add-data "dist\极简清理.exe;payload" ^
  --add-data "assets\minclean.ico;assets" ^
  --add-data "assets\minclean.png;assets" ^
  --version-file packaging\installer_version_info.txt ^
  --workpath build\_work_setup ^
  --distpath dist ^
  installer.py || goto :err
echo.
echo 打包完成：
echo   dist\极简清理.exe          （绿色单文件版）
echo   dist\极简清理-安装包.exe    （带安装向导的安装包）
goto :eof
:err
echo 打包失败，请检查上面的错误信息
exit /b 1
