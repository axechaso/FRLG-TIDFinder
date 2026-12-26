"""Create a disposable NRO from the private, pre-verified overlay. No deployment."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import uuid

src = Path(__file__).resolve().parent
root = src.parents[1]
lab = root.parent/".tmp/frlg-switch"
work = lab/"timer-study/timer1-local"
payload = work/"sd/atmosphere/contents/0100554023408000/romfs/FireRed_e.gba"
data = payload.read_bytes()
stamp = hashlib.sha256(data).hexdigest()
info = json.loads((root/"experiments/timer_data/timer1_overlay.json").read_text())
if len(data) != 16777216 or stamp != info["local_sha256"] or stamp != "c0fa5c48caf0319e60d0fa3f818cf8aa76444e43785a07f74eb8a4f5fdd1c334":
    raise ValueError("Unexpected measurement file")
token = "T1-" + uuid.uuid4().hex[:20]
out = work/"installer"
out.mkdir(exist_ok=True)
os.chdir(out)
dkp = lab/"dkp/opt/devkitpro"
os.environ["DEVKITPRO"] = Path(os.path.relpath(dkp)).as_posix()
nx = Path(os.environ["DEVKITPRO"])/"libnx"
cc = dkp/"devkitA64/bin/aarch64-none-elf-gcc.exe"
tools = dkp/"tools/bin"
os.environ["PATH"] = os.pathsep.join([str(cc.parent), str(tools), os.environ["PATH"]])
Path("local_name.h").write_text('#define TOKEN "'+token+'"\n#define EXPECTED_HASH '+','.join(hex(b) for b in bytes.fromhex(stamp))+'\n', encoding="ascii")
Path("data.s").write_text('.section .rodata\n.balign 4096\n.global payload\npayload:\n.incbin "' + Path(os.path.relpath(payload)).as_posix() + '"\n', encoding="ascii")
subprocess.run([cc, "-march=armv8-a+crc+crypto","-mtune=cortex-a57","-mtp=soft","-fPIE",
                "-D__SWITCH__","-std=gnu17","-O2","-Wall","-Wextra","-Werror",
                "-fdata-sections","-ffunction-sections","-isystem",nx/"include","-I.",
                "-specs="+(nx/"switch.specs").as_posix(),os.path.relpath(src/"install_once.c"),
                "data.s","-L",nx/"lib","-lnx","-o","install.elf"],check=True)
nro = Path(token+".nro")
subprocess.run([tools/"elf2nro.exe","install.elf",nro],check=True)
blob=nro.read_bytes()
if blob[16:20] != b"NRO0" or blob.count(data)!=1 or token.encode() not in blob or bytes.fromhex(stamp) not in blob:
    raise ValueError("NRO self-check failed")
Path("build.json").write_text(json.dumps(dict(name=nro.name,sha256=hashlib.sha256(blob).hexdigest(),length=len(blob),payload=stamp),indent=2))
print(Path("build.json").read_text())
