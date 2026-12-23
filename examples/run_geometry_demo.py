#!/usr/bin/env python3
"""Run real node methods and saved-mesh readback without ComfyUI or a GPU."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from comfyui_meshrepair.core import save_report
from comfyui_meshrepair.nodes import MeshRepairCleanup, MeshRepairDemoMesh, MeshRepairGate, MeshRepairInspect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory; existing directories are refused")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    source = MeshRepairDemoMesh().make("dirty_closed_box")[0]
    _, before, _, _ = MeshRepairInspect().inspect(source)
    candidate, after, _, _ = MeshRepairCleanup().cleanup(source)
    source.export(args.output / "source.ply")
    candidate.export(args.output / "candidate.ply")
    save_report(before, args.output, "before")
    save_report(after, args.output, "after")
    blocked = False
    try:
        MeshRepairGate().gate(candidate, after)
    except ValueError:
        blocked = True
    # This demo records its narrow fixture review; arbitrary user assets require
    # their own review. The original needs_review status is preserved.
    _, decision, status, _ = MeshRepairGate().gate(
        candidate, after, True,
        "Demo fixture: all 12 box triangles remain; the exact duplicate and unused vertex were removed.",
    )
    save_report(decision, args.output, "review_decision")
    import trimesh
    reopened = trimesh.load_mesh(args.output / "candidate.ply", process=False)
    _, readback, _, _ = MeshRepairInspect().inspect(reopened,
        '{"require_closed": true, "expected_components": 1, "expected_genus": 0}')
    save_report(readback, args.output, "readback")
    result = {
        "before": before["status"], "after": after["status"], "default_gate_blocked": blocked,
        "review_override_status": status, "readback": readback["status"],
        "source_faces": len(source.faces), "candidate_faces": len(candidate.faces),
        "scope": "Real Python nodes and mesh readback; no Hunyuan inference or ComfyUI UI was run",
    }
    (args.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    if result != {
        **result, "before": "failed", "after": "needs_review", "default_gate_blocked": True,
        "review_override_status": "needs_review", "readback": "ready", "source_faces": 13, "candidate_faces": 12,
    }:
        raise RuntimeError("Unexpected geometry demo result")


if __name__ == "__main__":
    main()
