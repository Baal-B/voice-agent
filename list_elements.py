"""
Prints the name of every button / field Windows reports in a window.
Use it to learn the exact names the agent sees (e.g. Paint's tools).

Run:   python list_elements.py
then click on the window you want to inspect within 5 seconds.
"""
import time

import vision  # noqa: F401  (applies the DPI fix)
from hands import Elements

print("Click on the window you want to inspect... (5 seconds)")
time.sleep(5)
items = [e for e in Elements().list(limit=600) if e["where"] == "window"]
for e in items:
    print(f"{e['type']:<14} {e['name']}")
print(f"\n{len(items)} elements")