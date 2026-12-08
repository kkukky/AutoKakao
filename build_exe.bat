@echo off
chcp 65001 >nul
echo [1/3] 필요한 라이브러리 설치 중...
pip install pyautogui pyperclip pyinstaller
echo [2/3] exe 만드는 중...
pyinstaller --onefile --noconsole --name CoordinatePaste CoordinatePaste.py
echo [3/3] 완료! dist 폴더의 CoordinatePaste.exe 를 사용하세요.
pause
