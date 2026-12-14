# -*- mode: python ; coding: utf-8 -*-
"""Build LatinReader.app.

The user's voice files are loaded from disk at runtime. They are filtered out
of the collected package data so a stray .onnx next to a library cannot be
copied into the app.

soxr resamples each sentence to 48 kHz before noise removal. The deep-filter
program is not a Python package. The app looks it up at runtime and does not
bundle that program.
"""

import os

from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = []

for package in ("piper_tts", "onnxruntime", "sounddevice", "numpy", "soxr"):
    try:
        package_datas, package_binaries, package_hidden = collect_all(package)
    except Exception as exc:
        raise SystemExit(f"Could not collect {package} for the app build: {exc}") from exc
    datas.extend(package_datas)
    binaries.extend(package_binaries)
    hiddenimports.extend(package_hidden)


def _is_voice_file(entry) -> bool:
    source = entry[0] if isinstance(entry, (tuple, list)) else entry
    name = str(source)
    return name.endswith(".onnx") or name.endswith(".onnx.json")


datas = [entry for entry in datas if not _is_voice_file(entry)]
binaries = [entry for entry in binaries if not _is_voice_file(entry)]

a = Analysis(
    [os.path.join(SPECPATH, "latin_reader_desktop", "__main__.py")],
    pathex=[SPECPATH],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="LatinReader",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="LatinReader",
)
app = BUNDLE(
    coll,
    name="LatinReader.app",
    icon=None,
    bundle_identifier="com.latinreader.desktop",
    info_plist={
        "CFBundleName": "Latin Reader",
        "CFBundleDisplayName": "Latin Reader",
        "CFBundleShortVersionString": "0.1.0",
        "CFBundleVersion": "0.1.0",
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "11.0",
    },
)
