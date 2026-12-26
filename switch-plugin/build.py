"""Build a manual-start FRLG-only USB module with an installed devkitPro."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import zipfile

root=Path(__file__).resolve().parent
build=root/"out"
build.mkdir(exist_ok=True)
os.chdir(build)
dkp=Path(os.environ["DEVKITPRO"]).resolve()
os.environ["DEVKITPRO"]=Path(os.path.relpath(dkp)).as_posix() if dkp.drive==build.drive else dkp.as_posix()
nx=Path(os.environ["DEVKITPRO"])/"libnx"
tool=dkp/"tools"/"bin"
cc=dkp/"devkitA64"/"bin"/"aarch64-none-elf-gcc"
os.environ["PATH"]=os.pathsep.join([str(cc.parent),str(tool),os.environ["PATH"]])
def run(*args):
    subprocess.run([str(a) for a in args],check=True)
run(cc,"-march=armv8-a+crc+crypto","-mtune=cortex-a57","-mtp=soft","-fPIE",
    "-D__SWITCH__","-std=gnu17","-Os","-Wall","-Wextra","-Werror",
    "-fdata-sections","-ffunction-sections","-isystem",nx/"include",
    "-specs="+(nx/"switch.specs").as_posix(),"../main.c","-L",nx/"lib",
    "-lnx","-o","frlg.elf")
out=Path("exefs")
out.mkdir(exist_ok=True)
run(tool/"elf2nso","frlg.elf",out/"main")
run(tool/"npdmtool","../frlg-usb.json",out/"main.npdm")
assert {f.name for f in out.iterdir()}=={"main","main.npdm"}
assert (out/"main").read_bytes()[:4]==b'NSO0'
assert (out/"main.npdm").read_bytes()[:4]==b'META'
run(tool/"build_pfs0",out,"exefs.nsp")
target=Path("exefs.nsp")
assert target.read_bytes()[:4]==b'PFS0'
print(target.stat().st_size,hashlib.sha256(target.read_bytes()).hexdigest())
tid=json.loads(Path("../frlg-usb.json").read_text())["program_id"][2:]
prefix="atmosphere/contents/"+tid+"/"
with zipfile.ZipFile("FRLG-USB-test.zip","w",zipfile.ZIP_DEFLATED) as z:
    z.write(target,prefix+"exefs.nsp")
    z.writestr(prefix+"toolbox.json",json.dumps({"name":"FRLG-USB","tid":tid,"requires_reboot":False}))
    for file in root.iterdir():
        if file.is_file():
            z.write(file,("src/" if file.suffix!='.md' else '')+file.name)
with zipfile.ZipFile("FRLG-USB-test.zip") as z:
    assert z.testzip() is None
