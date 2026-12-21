#!/bin/bash
set -e
V=${1:-v3.1}
cd "$(dirname "$0")" && python3 gen.py >/dev/null
rm -rf pkg && mkdir -p pkg/ServerConsole
cp -r out/ServerConsole_Builder/. pkg/ServerConsole/ && rm -rf pkg/ServerConsole/wheels && find pkg -name __pycache__ -prune -exec rm -rf {} +
mkdir -p pkg/ServerConsole_Server && cp -r out/ServerConsole_Server/. pkg/ServerConsole_Server/
[ -d pkg/ServerConsole/python ] && cp -r pkg/ServerConsole/python pkg/ServerConsole_Server/
cd pkg && zip -qr -9 ServerConsole_$V.zip ServerConsole && zip -qr -9 ServerConsole_Server_$V.zip ServerConsole_Server
if [ -d ../out/ServerConsole_Builder/wheels ]; then mkdir -p kit && cp -r ../out/ServerConsole_Builder/wheels kit/ && (cd kit && zip -qr -9 ../ServerConsole_BuildKit.zip wheels); fi
cp ../out/ServerConsole_TestLab.html ServerConsole_TestLab_$V.html
ls -la *.zip *.html
# Outputs are left in pkg/ (zip, build kit, Test Lab html).
