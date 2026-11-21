"""Build Task Harbor on the operating system that will run it."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    spec_args = [
        "--onedir", "--windowed",
        "--name", "Task Harbor", "--collect-data", "opus_manager", "--collect-data", "webview",
        "--specpath", str(ROOT / "build"), "--paths", str(ROOT),
        str(ROOT / "scripts" / "desktop_entry.py"),
    ]
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--workpath", str(ROOT / "build" / "desktop"),
               "--distpath", str(ROOT / "dist" / "desktop")]
    if sys.platform == "darwin":
        subprocess.run([sys.executable, "-m", "PyInstaller.utils.cliutils.makespec",
                        "--osx-bundle-identifier", "com.taskharbor.desktop", *spec_args], cwd=ROOT, check=True)
        spec = ROOT / "build" / "Task Harbor.spec"
        contents, replacements = re.subn(
            r"(?m)^(\s*)bundle_identifier=(.+),$",
            r"\1bundle_identifier=\2,\n\1info_plist={'NSMicrophoneUsageDescription': 'Task Harbor records audio only when you select Record audio.'},",
            spec.read_text(encoding="utf-8"),
        )
        if replacements != 1:
            raise RuntimeError("Could not configure the microphone permission in the macOS bundle.")
        spec.write_text(contents, encoding="utf-8")
        command.append(str(spec))
    else:
        command.extend(spec_args)
    subprocess.run(command, cwd=ROOT, check=True)
