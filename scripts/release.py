"""Stage only redistributable files. Build frontend and SpaceCam.exe beforehand."""
from pathlib import Path
import hashlib
import os
import shutil
import sys
import zipfile

BASE = Path(__file__).resolve().parents[1]
os.chdir(BASE)
cache = Path(".tools/v5")
stage = Path(".tools/v7/bundle")
stage.mkdir(exist_ok=False)
def copy(src, dest=None):
    path = Path(src)
    target = stage / (dest or path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if path.is_dir():
        shutil.copytree(path, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "direct_url.json", "uv_cache.json"))
    else:
        shutil.copy2(path, target)

def unpack(name, sha, dest):
    path = cache / name
    with path.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == sha
    with zipfile.ZipFile(path) as archive:
        archive.extractall(stage / dest)

unpack("py.zip", "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b", ".runtime")
unpack("brush-parts.zip", "b68e3e9cf052d51bf3ee30776fa5a364de7f2ba13b58443128ff797bb7bcfcd6", ".tools/brush")
(stage/".runtime/python311._pth").write_text("python311.zip\n.\nLib/site-packages\n..\n")
copy(".venv/Lib/site-packages", ".runtime/Lib/site-packages")
copy(".tools/v7/SpaceCam.exe", "SpaceCam.exe")
for path in ['config/reconstruction.json', 'config/engine-requirements.txt',
             'scripts/start.ps1','scripts/install.ps1','scripts/enable-cuda.cmd']:
    copy(path)
for folder in ("backend", "reconstruction"):
    for path in Path(folder).glob("*.py"):
        copy(path)
copy(".tools/v7/desktop", "frontend/dist")
for path in ("uv", "ffmpeg", "ffprobe"):
    copy(shutil.which(path), ".tools/bin/"+path+".exe")
copy(Path(shutil.which("ffmpeg")).parents[1]/"LICENSE", "notices/FFmpeg-LICENSE.txt")
copy(cache/"COLMAP-license.txt","notices/COLMAP-license.txt")
copy(cache/"uv-license.txt","notices/uv-license.txt")
copy("frontend/node_modules/@sparkjsdev/spark/LICENSE","notices/Spark-LICENSE.txt")
copy("frontend/node_modules/three/LICENSE","notices/three-LICENSE.txt")
sdk = Path(".tools/webview2-sdk-1.0.3650.58")
for path in ["lib/net462/Microsoft.Web.WebView2.Core.dll", "lib/net462/Microsoft.Web.WebView2.WinForms.dll",
             "runtimes/win-x64/native/WebView2Loader.dll", "LICENSE.txt", "NOTICE.txt"]:
    copy(sdk/path)
colmap = Path(".tools/colmap-3.11.1")
copy(colmap/"bin/colmap.exe")
for path in colmap.rglob("*.dll"):
    copy(path)
for path in Path(".venv-engine/Scripts").glob("*.dll"):
    if path.name.lower().startswith(("msvcp140","vcruntime140","concrt140","vcomp140")):
        copy(path, colmap/"bin"/path.name)
        copy(path, ".tools/brush/"+path.name)
copy('docs/发行版.md','SpaceCam使用说明.txt')
for path in stage.rglob("*"):
    if path.is_file() and path.suffix.lower() in {'.pem','.key','.p12','.jks','.ply','.ckpt','.mp4','.jpg','.log','.db'}:
        sys.exit(f"Unexpected payload: {path}")
print("Staging complete")
