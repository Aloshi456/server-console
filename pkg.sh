#!/bin/bash
set -e
V=${1:-v2.3}
cd "$(dirname "$0")" && python3 gen.py >/dev/null
rm -rf pkg && mkdir -p pkg/ServerConsole
cp -r out/ServerConsole_Builder/. pkg/ServerConsole/ && rm -rf pkg/ServerConsole/wheels && find pkg -name __pycache__ -prune -exec rm -rf {} +
cd pkg && zip -qr -9 ServerConsole_$V.zip ServerConsole
if [ -d ../out/ServerConsole_Builder/wheels ]; then mkdir -p kit && cp -r ../out/ServerConsole_Builder/wheels kit/ && (cd kit && zip -qr -9 ../ServerConsole_BuildKit.zip wheels); fi
cp ../out/ServerConsole_TestLab.html ServerConsole_TestLab_$V.html
ls -la *.zip *.html
# Outputs are left in pkg/ (zip, build kit, Test Lab html).
