"""Calcul des silhouettes, dans un programme à part : ``ShinriAddonManager.exe --silhouettes <dossier>``.

Le dossier contient ``travail.json`` et des images brutes ``0.rgb``, ``1.rgb``… Chaque réponse est un fichier ``0.masque``,
qui n'apparaît qu'une fois complet. Un incident ici (mémoire, bibliothèque absente) ne touche donc jamais le logiciel.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ARGUMENT = "--silhouettes"
JOB = "travail.json"


def main(folder: str) -> int:
    root = Path(folder)
    job = json.loads((root / JOB).read_text(encoding="utf-8"))
    import numpy as np
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.log_severity_level = 3
    options.intra_op_num_threads = max(1, min(8, (os.cpu_count() or 2) - 1))
    session = onnxruntime.InferenceSession(job["model"], options, providers=["CPUExecutionProvider"])
    name, side = session.get_inputs()[0].name, int(job["side"])
    mean, spread = (np.asarray(job[key], np.float32) for key in ("mean", "spread"))
    for number in range(int(job["count"])):
        pixels = np.fromfile(root / f"{number}.rgb", np.uint8).reshape(side, side, 3).astype(np.float32)
        pixels = (pixels / max(float(pixels.max()), 1e-6) - mean) / spread
        found = session.run(None, {name: pixels.transpose(2, 0, 1)[None]})[0][0, 0]
        low, high = float(found.min()), float(found.max())
        share = (found - low) / (high - low) if high - low > 1e-4 else np.zeros_like(found)
        draft = root / f"{number}.brouillon"
        (share * 255).round().astype(np.uint8).tofile(draft)
        os.replace(draft, root / f"{number}.masque")
    return 0


def run_if_asked(arguments: list[str] | None = None) -> int | None:
    """À appeler tout au début du programme. None : lancement normal."""
    arguments = sys.argv if arguments is None else arguments
    return main(arguments[2]) if len(arguments) == 3 and arguments[1] == ARGUMENT else None
