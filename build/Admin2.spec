# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path


project_root = Path(SPECPATH).resolve().parent
admin1_root = project_root / 'admin1'
admin2_root = project_root / 'admin2'


a = Analysis(
    [str(admin2_root / 'scheduling.py')],
    pathex=[str(project_root), str(admin1_root), str(admin2_root)],
    binaries=[],
    datas=[
        (str(admin1_root / 'scheduling.db'), 'scheduling_system'),
        (str(admin1_root / 'scheduling_system' / 'assets' / 'app.ico'), 'scheduling_system/assets'),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='Admin2',
    icon=str(admin1_root / 'scheduling_system' / 'assets' / 'app.ico'),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
