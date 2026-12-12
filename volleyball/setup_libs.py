#!/usr/bin/env python3
"""Give headless Chromium the system libraries this server lacks - without root.

The app user cannot apt-get install, but apt-get download works for anyone and
dpkg-deb -x unpacks a package anywhere. So: ldd the Chromium binary (and every
library already unpacked), map each "not found" library to its Ubuntu 24.04
package, download and unpack it into LIBS, and repeat until nothing is missing.
run_vb.sh then points LD_LIBRARY_PATH at LIBS. Prints what it did.

    python3 setup_libs.py <chromium binary> <libs dir>
"""

import glob
import os
import subprocess
import sys
import tempfile

# library file -> Ubuntu noble package (t64 names first; plain names as fallback)
PKG = {
    "libnspr4.so": "libnspr4", "libplc4.so": "libnspr4", "libplds4.so": "libnspr4",
    "libnss3.so": "libnss3", "libnssutil3.so": "libnss3", "libsmime3.so": "libnss3",
    "libatk-1.0.so.0": "libatk1.0-0t64", "libatk-bridge-2.0.so.0": "libatk-bridge2.0-0t64",
    "libatspi.so.0": "libatspi2.0-0t64", "libcups.so.2": "libcups2t64", "libdrm.so.2": "libdrm2",
    "libxkbcommon.so.0": "libxkbcommon0", "libXcomposite.so.1": "libxcomposite1",
    "libXdamage.so.1": "libxdamage1", "libXfixes.so.3": "libxfixes3", "libXrandr.so.2": "libxrandr2",
    "libXext.so.6": "libxext6", "libX11.so.6": "libx11-6", "libxcb.so.1": "libxcb1",
    "libXau.so.6": "libxau6", "libXdmcp.so.6": "libxdmcp6", "libXrender.so.1": "libxrender1",
    "libXi.so.6": "libxi6", "libxshmfence.so.1": "libxshmfence1",
    "libgbm.so.1": "libgbm1", "libwayland-server.so.0": "libwayland-server0",
    "libpango-1.0.so.0": "libpango-1.0-0", "libcairo.so.2": "libcairo2",
    "libasound.so.2": "libasound2t64", "libdbus-1.so.3": "libdbus-1-3", "libexpat.so.1": "libexpat1",
    "libglib-2.0.so.0": "libglib2.0-0t64", "libgobject-2.0.so.0": "libglib2.0-0t64",
    "libgio-2.0.so.0": "libglib2.0-0t64", "libgmodule-2.0.so.0": "libglib2.0-0t64",
    "libavahi-common.so.3": "libavahi-common3", "libavahi-client.so.3": "libavahi-client3",
    "libharfbuzz.so.0": "libharfbuzz0b", "libfribidi.so.0": "libfribidi0", "libthai.so.0": "libthai0",
    "libdatrie.so.1": "libdatrie1", "libgraphite2.so.3": "libgraphite2-3",
    "libpixman-1.so.0": "libpixman-1-0", "libpng16.so.16": "libpng16-16t64",
    "libfontconfig.so.1": "libfontconfig1", "libfreetype.so.6": "libfreetype6",
    "libxcb-render.so.0": "libxcb-render0", "libxcb-shm.so.0": "libxcb-shm0",
    "libxcb-randr.so.0": "libxcb-randr0", "libxcb-dri3.so.0": "libxcb-dri3-0",
    "libxcb-present.so.0": "libxcb-present0", "libxcb-sync.so.1": "libxcb-sync1",
    "libxcb-xfixes.so.0": "libxcb-xfixes0", "libbsd.so.0": "libbsd0", "libmd.so.0": "libmd0",
    "libbrotlidec.so.1": "libbrotli1", "libbrotlicommon.so.1": "libbrotli1",
    "libgnutls.so.30": "libgnutls30t64", "libz.so.1": "zlib1g", "libffi.so.8": "libffi8",
    "libpcre2-8.so.0": "libpcre2-8-0", "libmount.so.1": "libmount1", "libselinux.so.1": "libselinux1",
    "libblkid.so.1": "libblkid1", "libsystemd.so.0": "libsystemd0",
}


def missing(binary, libs):
    env = dict(os.environ, LD_LIBRARY_PATH=":".join(lib_dirs(libs)))
    targets = [binary] + glob.glob(os.path.join(libs, "**", "*.so*"), recursive=True)
    out = set()
    for t in targets:
        if not os.path.isfile(t):
            continue
        r = subprocess.run(["ldd", t], capture_output=True, text=True, env=env)
        out |= {ln.split()[0] for ln in r.stdout.splitlines() if "not found" in ln}
    return out


def lib_dirs(libs):
    return sorted({os.path.dirname(p) for p in glob.glob(os.path.join(libs, "**", "*.so*"), recursive=True)})


def fetch(pkg, libs):
    names = [pkg] + ([pkg[:-3]] if pkg.endswith("t64") else [pkg + "t64"])
    with tempfile.TemporaryDirectory() as tmp:
        for name in names:
            r = subprocess.run(["apt-get", "download", "-q", name], cwd=tmp, capture_output=True, text=True)
            debs = glob.glob(os.path.join(tmp, "*.deb"))
            if r.returncode == 0 and debs:
                for d in debs:
                    subprocess.run(["dpkg-deb", "-x", d, libs], check=True)
                return name
            err = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["?"]
    print(f"   could not download {pkg}: {err[0]}")
    return None


def main():
    binary, libs = sys.argv[1], sys.argv[2]
    os.makedirs(libs, exist_ok=True)
    tried = set()
    for round_ in range(8):
        need = missing(binary, libs)
        if not need:
            print(f"setup_libs: nothing missing (round {round_})")
            return
        pkgs = {PKG.get(n) for n in need} - {None} - tried
        unknown = sorted(n for n in need if n not in PKG)
        print(f"setup_libs round {round_}: missing {' '.join(sorted(need))}")
        if unknown:
            print(f"   no package known for: {' '.join(unknown)}")
        if not pkgs:
            break
        for p in sorted(pkgs):
            tried.add(p)
            got = fetch(p, libs)
            if got:
                print(f"   unpacked {got}")
    left = missing(binary, libs)
    print("setup_libs: still missing " + (" ".join(sorted(left)) if left else "nothing"))


if __name__ == "__main__":
    main()
