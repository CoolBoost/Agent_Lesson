import subprocess
import sys
import time

subprocess.Popen([sys.executable, "/home/coolboost/agent/app.py"])
print("后端已成功运行~")
time.sleep(1)
subprocess.Popen([sys.executable, "/home/coolboost/agent/webui.py"])
print("前端已成功运行~")