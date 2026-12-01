@echo off
pushd "%~dp0"
python "%~dp0rar_unpacker.py" --test %*
popd
pause
