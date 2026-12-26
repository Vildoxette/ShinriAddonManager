"""Faux gmad.exe pour les tests : « gmad.exe extract -file X.gma -out DOSSIER ».

Il embarque sa propre lecture minimale de GMA (indépendante du logiciel testé) et se comporte
selon la variable d'environnement FAKE_GMAD_MODE :

  ok (défaut) | fail | noop | partial | badcode | escape | hang | shortfile | verbose
"""

import json
import os
import struct
import sys
import time


def read_gma(path):
    data = open(path, "rb").read()
    assert data[:4] == b"GMAD", "not a GMA"
    pos = 5 + 16
    if data[4] > 1:
        while True:
            end = data.index(b"\0", pos)
            text = data[pos:end]
            pos = end + 1
            if not text:
                break
    for _ in range(3):
        pos = data.index(b"\0", pos) + 1
    pos += 4
    entries = []
    while True:
        (number,) = struct.unpack_from("<I", data, pos)
        pos += 4
        if number == 0:
            break
        end = data.index(b"\0", pos)
        name = data[pos:end].decode()
        pos = end + 1
        size, _crc = struct.unpack_from("<qI", data, pos)
        pos += 12
        entries.append((name, size))
    files = []
    for name, size in entries:
        files.append((name, data[pos : pos + size]))
        pos += size
    return files


def main():
    args = sys.argv[1:]
    log = os.environ.get("FAKE_GMAD_LOG")
    if log:
        with open(log, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(args) + "\n")
    if not args or args[0] != "extract" or "-file" not in args or "-out" not in args:
        print("usage: gmad extract -file <gma> -out <dir>")
        return 2
    gma = args[args.index("-file") + 1]
    out = args[args.index("-out") + 1]
    mode = os.environ.get("FAKE_GMAD_MODE", "ok")

    if mode == "fail":
        print("Failed to open file")
        return 1
    if mode == "noop":
        print("Done!")
        return 0
    if mode == "hang":
        time.sleep(60)
        return 0
    if mode == "verbose":
        for index in range(60000):
            print(f"Extracting file number {index} with a rather long descriptive line to fill the pipe quickly")

    files = read_gma(gma)
    if mode == "partial":
        files = files[: max(1, len(files) // 2)]
    for index, (name, content) in enumerate(files):
        target = os.path.join(out, *name.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if mode == "shortfile" and index == 0:
            content = content[:-1]
        with open(target, "wb") as handle:
            handle.write(content)
    if mode == "escape":
        with open(os.path.join(out, "..", "escaped.txt"), "w") as handle:
            handle.write("hors du dossier")
    print("Done!")
    return 3 if mode == "badcode" else 0


if __name__ == "__main__":
    sys.exit(main())
