from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files
import os
import plistlib
root=Path(SPECPATH).resolve().parents[1]
version={}
exec((root/'app/version.py').read_text(),version)
data=[(str(root/'app/radios.json'),'.'),
      (str(root/'vendor/natural-earth/land.json'),'.'),
      (str(root/'vendor/country-files/cty.dat'),'.'),
      (str(root/'vendor/us-states/states.sqlite3'),'.'),
      (str(root/'LICENSE'),'licenses'),(str(root/'vendor/ft8_lib/LICENSE'),'licenses/ft8_lib'),
      (str(root/'vendor/natural-earth/README.md'),'licenses/natural-earth'),
      (str(root/'vendor/country-files/LICENSE'),'licenses/country-files'),
      (str(root/'vendor/us-states/README.md'),'licenses/us-states'),
      (str(root/'docs/meshcore-updater-LICENSE'),'licenses/meshcore-updater')]
data.extend([(str(root/'vendor/ft8_lib/fft/COPYING'),'licenses/kissfft'),(str(root/'vendor/ft8_lib/fft/LICENSES/BSD-3-Clause'),'licenses/kissfft')])
data+=collect_data_files('certifi')
icon_info={}
icon_file=root/"docs/images/icon.png"
icon_resources=os.environ.get('MACOS_ICON_RESOURCES')
if icon_resources:
    resource_path=Path(icon_resources)
    assert (resource_path/'Assets.car').is_file(), 'Missing layered icon catalog'
    data.append((str(resource_path/'Assets.car'),'.'))
    with (resource_path/'icon-info.plist').open('rb') as stream:
        icon_info=plistlib.load(stream)
    assert icon_info.get('CFBundleIconName')=='AppIcon'
    if (resource_path/'AppIcon.icns').is_file():
        icon_file=resource_path/'AppIcon.icns'
    else:
        icon_info.pop('CFBundleIconFile',None)

a=Analysis([str(root/'app/icomzero')],pathex=[str(root/'app')],
  binaries=[(str(root/'build/icomzero-ft8-decode'),'.'),(str(root/'build/icomzero-ft8-encode'),'.')],
  datas=data,hiddenimports=[p.stem for p in (root/'app').glob('*.py')]+['sounddevice','paho.mqtt.client','PIL.ImageTk'],
  hookspath=[],runtime_hooks=[str(root/'packaging/macos/runtime_hook.py')],excludes=[],noarchive=False)
pyz=PYZ(a.pure)
exe=EXE(pyz,a.scripts,[],exclude_binaries=True,name='ICOMzero',debug=False,
  bootloader_ignore_signals=False,strip=False,upx=False,console=False,target_arch='arm64',
  codesign_identity=os.environ.get('MACOS_CODESIGN_IDENTITY'),
  entitlements_file=str(root/'packaging/macos/entitlements.plist'))
coll=COLLECT(exe,a.binaries,a.datas,strip=False,upx=False,name='ICOMzero')
app=BUNDLE(coll,name='ICOMzero.app',icon=str(icon_file),
 bundle_identifier='net.c0r.icomzero',version=version['VERSION'],info_plist={
 'CFBundleDisplayName':'ICOMzero','CFBundleShortVersionString':version['VERSION'],
 'NSHighResolutionCapable':True,'LSMinimumSystemVersion':'26.0',
 'NSMicrophoneUsageDescription':'Transmit your voice to your radio while you hold Talk or P.',
 'NSLocalNetworkUsageDescription':'Connect directly to your radio for receive audio and radio control.',
 'NSHumanReadableCopyright':'ICOMzero contributors. GPL-3.0-only.',**icon_info})
