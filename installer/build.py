"""Build ATSA-setup.exe: Python portabel + dependensi + helper capture + Inno Setup.

Jalankan dari root project:  .venv\\Scripts\\python installer\\build.py
Butuh: .NET SDK 8/9 dan Inno Setup 6 (winget install JRSoftware.InnoSetup).
Hasil: installer\\dist\\ATSA-setup-<versi>.exe
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

VERSION = "1.2.0"
PY_VER = "3.12.10"   # rilis 3.12 terakhir yang punya paket embeddable
PY_URL = f"https://www.python.org/ftp/python/{PY_VER}/python-{PY_VER}-embed-amd64.zip"

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "installer"
CACHE = HERE / "cache"
STAGE = HERE / "build" / "ATSA"
DIST = HERE / "dist"
APP_FILES = ["app.py", "LICENSE", "README.md", ".env.example"]
APP_DIRS = ["atsa", "web"]


def step(msg: str) -> None:
    print(f"\n=== {msg}", flush=True)


def run(cmd: list[str], **kw) -> None:
    print("  $", " ".join(map(str, cmd)), flush=True)
    subprocess.run(cmd, check=True, **kw)


def find_iscc() -> str:
    for p in (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Inno Setup 6/ISCC.exe",
              Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
              Path(r"C:\Program Files\Inno Setup 6\ISCC.exe")):
        if p.exists():
            return str(p)
    sys.exit("ISCC.exe tidak ditemukan. Install Inno Setup 6: winget install JRSoftware.InnoSetup")


def python_embed() -> None:
    step(f"Python {PY_VER} embeddable")
    CACHE.mkdir(parents=True, exist_ok=True)
    zf = CACHE / Path(PY_URL).name
    if not zf.exists():
        print("  unduh", PY_URL)
        urllib.request.urlretrieve(PY_URL, zf)
    pydir = STAGE / "python"
    with zipfile.ZipFile(zf) as z:
        z.extractall(pydir)
    # ._pth menentukan sys.path sepenuhnya: tambah site-packages, root aplikasi (..), dan aktifkan site
    pth = next(pydir.glob("python3*._pth"))
    pth.write_text(f"{pth.stem.replace('._', '')}.zip\n.\nLib\\site-packages\n..\nimport site\n", encoding="utf-8")


def python_packages() -> None:
    step("Dependensi Python (tanpa CUDA; CUDA diunduh installer bila dipilih)")
    reqs = [l.strip() for l in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#") and not l.lower().startswith("nvidia")]
    site = STAGE / "python" / "Lib" / "site-packages"
    run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-warn-script-location",
         "--only-binary=:all:", "--target", str(site), "pip", *reqs])
    # bersihkan yang tidak perlu di runtime
    for p in site.rglob("__pycache__"):
        shutil.rmtree(p, ignore_errors=True)
    shutil.rmtree(site / "bin", ignore_errors=True)


def helper() -> None:
    step("Helper capture ProcLoopback.exe (self-contained, tanpa perlu .NET di PC pengguna)")
    run(["dotnet", "publish", str(ROOT / "native" / "ProcLoopback"), "-c", "Release", "-r", "win-x64",
         "--self-contained", "true", "-p:PublishSingleFile=true", "-p:EnableCompressionInSingleFile=true",
         "-p:DebugType=none", "--source", "https://api.nuget.org/v3/index.json",
         "-o", str(STAGE / "bin"), "--nologo"])


def app_files() -> None:
    step("File aplikasi")
    for f in APP_FILES:
        shutil.copy2(ROOT / f, STAGE / f)
    for d in APP_DIRS:
        shutil.copytree(ROOT / d, STAGE / d, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (STAGE / "docs").mkdir()
    shutil.copy2(ROOT / "docs" / "alur-sistem.html", STAGE / "docs" / "alur-sistem.html")
    shutil.copy2(HERE / "ATSA.bat", STAGE / "ATSA.bat")
    # Model deteksi pembicara (±28 MB) dibundel agar langsung jalan offline
    sys.path.insert(0, str(ROOT))
    from atsa import diarize
    if not diarize.ensure_models():
        sys.exit("Model diarization gagal diunduh")
    shutil.copytree(diarize.MODELS_DIR, STAGE / "models" / "diarization")
    shutil.copy2(HERE / "atsa.ico", STAGE / "atsa.ico")


def precompile() -> None:
    # .pyc dibundel supaya jalan pertama setelah instal tidak perlu mengompilasi ribuan file (dan dipindai
    # antivirus satu per satu). unchecked-hash: tidak bergantung pada timestamp file setelah diinstal.
    step("Prakompilasi .pyc")
    py = STAGE / "python" / "python.exe"
    subprocess.run([str(py), "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash",
                    "python/Lib/site-packages", "atsa", "app.py"], cwd=STAGE)   # error di file uji paket diabaikan


def smoke_test() -> None:
    step("Uji import di Python portabel")
    run([str(STAGE / "python" / "python.exe"), "-c",
         "import app, faster_whisper, sounddevice, pycaw, anthropic, sherpa_onnx; print('import ok')"], cwd=STAGE)


def inno() -> None:
    step("Inno Setup")
    DIST.mkdir(exist_ok=True)
    run([find_iscc(), f"/DAppVersion={VERSION}", f"/DStageDir={STAGE}", f"/O{DIST}", str(HERE / "atsa.iss")])


if __name__ == "__main__":
    if STAGE.exists():
        shutil.rmtree(STAGE)
    STAGE.mkdir(parents=True)
    python_embed()
    python_packages()
    helper()
    app_files()
    precompile()
    smoke_test()
    inno()
    out = next(DIST.glob(f"ATSA-setup-{VERSION}.exe"))
    print(f"\nSelesai: {out} ({out.stat().st_size / 1e6:.0f} MB)")
