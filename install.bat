@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Установка зависимостей GeoHelper ===
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo Создан файл .env из .env.example
)
echo.
echo Готово! Теперь запустите run.bat и укажите API-ключ в настройках (кнопка шестеренки).
pause
