"""Create a local two-use NRO containing only the measurement edits and hashes. No deployment."""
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
import sys
sys.path.insert(0,str(root))
from experiments.timer_ns_sound import audio_copy
audio = hashlib.sha256(audio_copy(data)).hexdigest()
if audio != "b68d1363acc87366fa51f89943fbfd0fff2286cbb9dfdc5729ceca7773cf11ae":
    raise ValueError("Unexpected audio change")
token = "T1-" + uuid.uuid4().hex[:20]
out = work/"swap"
out.mkdir(exist_ok=True)
os.chdir(out)
dkp = lab/"dkp/opt/devkitpro"
os.environ["DEVKITPRO"] = Path(os.path.relpath(dkp)).as_posix()
nx = Path(os.environ["DEVKITPRO"])/"libnx"
cc = dkp/"devkitA64/bin/aarch64-none-elf-gcc.exe"
tools = dkp/"tools/bin"
os.environ["PATH"] = os.pathsep.join([str(cc.parent), str(tools), os.environ["PATH"]])
def byte_list(digest):
    return ",".join(hex(b) for b in bytes.fromhex(digest))
Path("local_name.h").write_text('#define TOKEN "'+token+'"\n#define BASE_HASH '+byte_list(stamp)+'\n#define AUDIO_HASH '+byte_list(audio)+'\n',encoding="ascii")
subprocess.run([cc, "-march=armv8-a+crc+crypto","-mtune=cortex-a57","-mtp=soft","-fPIE",
                "-D__SWITCH__","-std=gnu17","-O2","-Wall","-Wextra","-Werror",
                "-fdata-sections","-ffunction-sections","-isystem",nx/"include","-I.",
                "-specs="+(nx/"switch.specs").as_posix(),os.path.relpath(src/"sound_swap.c"),
                "-L",nx/"lib","-lnx","-o","install.elf"],check=True)
nro = Path(token+".nro")
subprocess.run([tools/"nacptool.exe","--create","0 FRLG Timer1 Restore","Local measurement","1.1","app.nacp"],check=True)
subprocess.run([tools/"elf2nro.exe","install.elf",nro,"--nacp=app.nacp"],check=True)
blob=nro.read_bytes()
if blob[16:20] != b"NRO0" or len(blob)>1000000 or bytes.fromhex(audio) not in blob or token.encode() not in blob or bytes.fromhex(stamp) not in blob:
    raise ValueError("NRO self-check failed")
Path("build.json").write_text(json.dumps(dict(name=nro.name,sha256=hashlib.sha256(blob).hexdigest(),length=len(blob),base=stamp,audio=audio),indent=2))
print(Path("build.json").read_text())
