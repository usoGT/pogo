import os
import sys
from PyInstaller.utils.hooks import collect_data_files

sys.path.insert(0, SPECPATH)
from version import __version__

mac = sys.platform == "darwin"
icon = "assets/icon.icns" if mac else "assets/icon.ico"
hidden = {"darwin": ["backend_mac"], "win32": ["backend_win"]}.get(sys.platform, ["backend_null"])
identity = os.environ.get("CODESIGN_ID") or None
a = Analysis(["app.py"], datas=collect_data_files("customtkinter"), hiddenimports=hidden)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, exclude_binaries=True, name="Pogo", console=False, icon=icon,
          codesign_identity=identity,
          entitlements_file="packaging/entitlements.plist" if identity else None)
coll = COLLECT(exe, a.binaries, a.datas, name="Pogo")
if mac:
    app = BUNDLE(coll, name="Pogo.app", icon=icon, bundle_identifier="com.usogt.pogo",
                 info_plist={
                     "CFBundleDisplayName": "Pogo",
                     "CFBundleShortVersionString": __version__,
                     "CFBundleVersion": __version__,
                     "NSHighResolutionCapable": True,
                     "NSAppSleepDisabled": True,
                     "NSLocalNetworkUsageDescription":
                         "Pogo, aynı ağdaki diğer bilgisayarını bulmak ve bağlanmak için kullanır.",
                 })
