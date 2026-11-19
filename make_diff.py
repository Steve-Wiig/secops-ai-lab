import difflib
import sys

with open("tools/web_ui/server.py.bak", "r", encoding="utf-8") as f:
    a = f.readlines()
with open("tools/web_ui/server.py", "r", encoding="utf-8") as f:
    b = f.readlines()
for line in difflib.unified_diff(
    a, b, fromfile="tools/web_ui/server.py.bak", tofile="tools/web_ui/server.py", lineterm=""
):
    sys.stdout.write(line + "\n")
