"""Rebuild the Windows x64 curve kernel in build/ using the installed MSVC and Windows SDK."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
OUT = ROOT / "build" / "mathParam" / "native" / "constitutive"
DLL = "constitutive_x64.dll"


def toolchain():
    pf = Path(os.environ["ProgramFiles(x86)"])
    where = pf/"Microsoft Visual Studio/Installer/vswhere.exe"
    result = subprocess.check_output(
        [where, "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
         "-property", "installationPath", "-utf8"], encoding="utf-8").strip()
    if not result:
        raise SystemExit("Visual Studio x64 C++ build tools required")
    vc = Path(result)/"VC"
    version = (vc/"Auxiliary/Build/Microsoft.VCToolsVersion.default.txt").read_text().strip()
    tools = vc/"Tools/MSVC"/version
    sdk = pf/"Windows Kits/10"
    versions = [v.name for v in (sdk/"Include").iterdir() if (v/"ucrt/math.h").is_file()
                and (sdk/"Lib"/v.name/"um/x64/kernel32.lib").is_file()]
    headers = sdk/"Include"/max(versions, key=lambda val: tuple(map(int,val.split("."))))
    libs = sdk/"Lib"/headers.name
    env = os.environ.copy()
    for key in ("CL","_CL_","LINK","_LINK_"):
        env.pop(key, None)
    env["INCLUDE"] = os.pathsep.join(map(str, [tools/"include",headers/"ucrt",headers/"shared",headers/"um"]))
    env["LIB"] = os.pathsep.join(map(str, [tools/"lib/x64",libs/"ucrt/x64",libs/"um/x64"]))
    binpath = tools/"bin/Hostx64/x64"
    env["PATH"] = str(binpath) + os.pathsep + str(Path(os.environ["SystemRoot"])/"System32")
    print(f"MSVC {version}, Windows SDK {headers.name}")
    return binpath/"cl.exe", env


def build():
    if sys.platform != "win32" or sys.maxsize < 2**32:
        raise SystemExit("This optional target requires Windows x64")
    OUT.mkdir(exist_ok=True, parents=True)
    cl, env = toolchain()
    # No /fp:fast, reassociation, contraction or approximate elementary functions.
    subprocess.run([cl, "/nologo", "/std:c11", "/W4", "/WX", "/O2", "/fp:strict",
                    "/MD", "/LD", "/guard:cf", "/GS", "/Brepro", "/utf-8", "/Fe:"+DLL,
                    str(HERE/"curve.c"), "/link", "/Brepro", "/INCREMENTAL:NO", "/DYNAMICBASE",
                    "/NXCOMPAT", "/guard:cf", "/OPT:REF", "/OPT:ICF"],
                   cwd=OUT, env=env, check=True)
    binary = OUT / DLL
    print(binary, binary.stat().st_size, hashlib.sha256(binary.read_bytes()).hexdigest())


if __name__ == "__main__":
    build()
