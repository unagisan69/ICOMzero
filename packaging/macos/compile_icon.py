"""Compile the layered macOS icon with Apple's Xcode 26+ asset compiler."""

from pathlib import Path
import plistlib
import subprocess
import sys


def compile_icon(output):
    output = Path(output).resolve()
    source = Path(__file__).resolve().parent / "AppIcon.icon"
    try:
        subprocess.run(["xcrun", "--find", "actool"], check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError) as error:
        raise SystemExit(
            "Liquid Glass icons require Xcode 26+ (actool). Install Xcode and set "
            "DEVELOPER_DIR to its Contents/Developer folder. Command Line Tools "
            "and a flattened ICNS cannot compile OS tint/clear appearances. "
            "For a legacy development build only, set MACOS_LEGACY_ICON=1."
        ) from error
    output.mkdir(parents=True, exist_ok=True)
    partial = output / "icon-info.plist"
    subprocess.run(
        [
            "xcrun",
            "actool",
            "--platform",
            "macosx",
            "--target-device",
            "mac",
            "--minimum-deployment-target",
            "26.0",
            "--app-icon",
            "AppIcon",
            "--include-all-app-icons",
            "--lightweight-asset-runtime-mode=enabled",
            "--output-partial-info-plist",
            str(partial),
            "--compile",
            str(output),
            str(source),
        ],
        check=True,
    )
    if not (output / "Assets.car").is_file():
        raise SystemExit("Apple asset compiler did not produce Assets.car")
    with partial.open("rb") as stream:
        info = plistlib.load(stream)
    if info.get("CFBundleIconName") != "AppIcon":
        raise SystemExit("Apple asset compiler did not register the AppIcon rendition")
    print(
        "Compiled layered AppIcon (Assets.car); verify Default/Dark/Clear/Tinted in macOS."
    )


if __name__ == "__main__":
    compile_icon(sys.argv[1])
