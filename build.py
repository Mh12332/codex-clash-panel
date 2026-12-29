"""Build the Windows x64 single-file release. No profile data is collected."""

import hashlib
import importlib.metadata
import os
import struct
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

root = Path(__file__).resolve().parent
work = root / "build"
dist = root / "dist"


def make_icon():
    image = Image.new("RGBA", (256, 256))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((5, 5, 250, 250), radius=60, fill="#00776B")
    for x, y in ((98, 90), (158, 166)):
        draw.rounded_rectangle((49, y - 9, 207, y + 9), radius=9, fill="white")
        draw.ellipse((x - 31, y - 31, x + 31, y + 31), fill="white")
        draw.ellipse((x - 15, y - 15, x + 15, y + 15), fill="#00776B")
    image.save(work / "panel.ico", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])


def notices():
    prefix = Path(sys.base_prefix)
    licenses = [("CPython", prefix / "LICENSE.txt"), ("Tk", prefix / "tcl/tk8.6/license.terms")]
    for dep, filename in [("PyYAML", "LICENSE"), ("PyInstaller", "COPYING.txt")]:
        info = importlib.metadata.distribution(dep)
        path = next(f for f in info.files if f.name == filename)
        licenses.append((dep, info.locate_file(path)))
    content = "\n\n".join(title + "\n" + path.read_text("utf-8") for title, path in licenses)
    (dist / "THIRD_PARTY_NOTICES.txt").write_text(content, encoding="utf-8", newline="\n")


def main():
    if os.name != "nt" or struct.calcsize("P") != 8 or sys.version_info[:2] != (3, 12):
        raise SystemExit("Build with 64-bit CPython 3.12 on Windows.")
    work.mkdir(exist_ok=True)
    dist.mkdir(exist_ok=True)
    make_icon()
    notices()
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--onefile",
            "--windowed",
            "--noconfirm",
            "--noupx",
            "--name",
            "CodexClashPanel",
            "--icon",
            str(work / "panel.ico"),
            "--specpath",
            str(work),
            "--workpath",
            str(work / "freeze"),
            "--distpath",
            str(dist),
            "--add-data",
            f"{root / 'src/templates/routes.js'}:templates",
            "--add-data",
            f"{root / 'src/templates/snapshot.html'}:templates",
            "--add-data",
            f"{dist / 'THIRD_PARTY_NOTICES.txt'}:.",
            "--hidden-import=encodings.idna",
            "--exclude-module=PIL",
            "--exclude-module=pytest",
            str(root / "src/panel.py"),
        ],
        cwd=root,
        check=True,
    )
    exe = dist / "CodexClashPanel.exe"
    digest = hashlib.sha256(exe.read_bytes()).hexdigest()
    (dist / "SHA256SUMS.txt").write_text(f"{digest}  {exe.name}\n", encoding="ascii", newline="\n")
    print(f"{exe.name}  SHA256 {digest}")


if __name__ == "__main__":
    main()
