@echo off
pushd "%~dp0"
python "%~dp0rar_unpacker.py" %*
popd
pause
