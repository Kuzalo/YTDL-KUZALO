# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec — bundles three exes that share one _internal/.

  - ytdl-kuzalo.exe        (console=True)  CLI / dev / debug
  - ytdl-kuzalo-server.exe (console=False) silent daemon launched by Task Scheduler
  - ytdl-kuzalo-wizard.exe (console=False) Tk config wizard (install + Edit settings)

Run from project root:
    python -m PyInstaller ytdl-kuzalo.spec --noconfirm
Output: dist/ytdl-kuzalo/<exes + _internal/>
"""

from PyInstaller.utils.hooks import collect_submodules

block_cipher = None

# yt-dlp loads extractors and post-processors dynamically; collect them all.
ytdlp_hidden = collect_submodules("yt_dlp")

ICON = "assets/logo.ico"

# ---------------------------------------------------------- CLI exe
# NB: entry-point scripts live OUTSIDE the package so PyInstaller preserves
# package context for ytdl_kuzalo's relative imports.
cli_a = Analysis(
    ["src/ytdl_kuzalo_cli.py"],
    pathex=["src"],
    binaries=[],
    datas=[],
    hiddenimports=ytdlp_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["config"],  # user's optional config.py, never bundle
    noarchive=False,
    optimize=0,
)
cli_pyz = PYZ(cli_a.pure, cipher=block_cipher)
cli_exe = EXE(
    cli_pyz,
    cli_a.scripts,
    [],
    exclude_binaries=True,
    name="ytdl-kuzalo",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    icon=ICON,
)

# ---------------------------------------------------------- Daemon exe
srv_a = Analysis(
    ["src/ytdl_kuzalo_server.py"],
    pathex=["src"],
    binaries=[],
    datas=[],
    hiddenimports=ytdlp_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["config"],
    noarchive=False,
    optimize=0,
)
srv_pyz = PYZ(srv_a.pure, cipher=block_cipher)
srv_exe = EXE(
    srv_pyz,
    srv_a.scripts,
    [],
    exclude_binaries=True,
    name="ytdl-kuzalo-server",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=ICON,
)

# ---------------------------------------------------------- Wizard exe (Tk)
# Bundles assets/logo.ico so the window can use it via sys._MEIPASS at runtime.
wiz_a = Analysis(
    ["src/ytdl_kuzalo_wizard.py"],
    pathex=["src"],
    binaries=[],
    datas=[("assets/logo.ico", "assets")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["config"],
    noarchive=False,
    optimize=0,
)
wiz_pyz = PYZ(wiz_a.pure, cipher=block_cipher)
wiz_exe = EXE(
    wiz_pyz,
    wiz_a.scripts,
    [],
    exclude_binaries=True,
    name="ytdl-kuzalo-wizard",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=ICON,
)

# ---------------------------------------------------------- Single COLLECT
coll = COLLECT(
    cli_exe, cli_a.binaries, cli_a.zipfiles, cli_a.datas,
    srv_exe, srv_a.binaries, srv_a.zipfiles, srv_a.datas,
    wiz_exe, wiz_a.binaries, wiz_a.zipfiles, wiz_a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="ytdl-kuzalo",
)
