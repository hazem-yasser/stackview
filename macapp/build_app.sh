#!/bin/bash
# Makes "Stackview Studio.app" in the tool's folder. Run it once, and again if you move the folder.
set -e
HERE="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-$(python3 -c 'import sys; print(sys.executable)')}"
"$PY" -c 'import gdstk, numpy, mapbox_earcut, trimesh, matplotlib, scipy' || { echo "Install the packages first:  $PY -m pip install -r requirements.txt"; exit 1; }
APP="$HERE/Stackview Studio.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
swiftc -O -o "$APP/Contents/MacOS/StackviewStudio" "$HERE/macapp/main.swift" -framework Cocoa -framework WebKit
"$PY" - "$APP/Contents/Info.plist" "$HERE" "$PY" <<'P'
import plistlib, sys
plistlib.dump({
    "CFBundleName": "Stackview Studio", "CFBundleIdentifier": "local.stackview.studio", "CFBundleExecutable": "StackviewStudio",
    "CFBundlePackageType": "APPL", "CFBundleShortVersionString": "1.0", "CFBundleVersion": "1", "NSHighResolutionCapable": True,
    "LSMinimumSystemVersion": "12.0", "StudioFolder": sys.argv[2], "StudioPython": sys.argv[3],
    "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
    "CFBundleDocumentTypes": [{"CFBundleTypeName": "GDSII layout", "CFBundleTypeRole": "Viewer", "LSHandlerRank": "Alternate",
                               "CFBundleTypeExtensions": ["gds", "gds2", "gdsii"]}]}, open(sys.argv[1], "wb"))
P
codesign --force -s - "$APP" 2>/dev/null
echo "Made: $APP"
