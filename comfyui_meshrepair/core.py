"""Use Mesh Repair MCP's Python engine without launching an MCP server."""

from copy import deepcopy
from importlib.metadata import version
import json
from pathlib import Path
import re
import tempfile


MAX_VERTICES = 1_000_000
MAX_FACES = 1_000_000
REPORT_TYPE = "comfyui-meshrepair/1"
STATUSES = {"ready", "needs_review", "failed"}


def _dependencies():
    try:
        import trimesh
        from mesh_repair_advanced import MeshData, RepairPolicy, RepairSession
        from mesh_repair_advanced.acceptance import evaluate, freeze_contract
    except ImportError as exc:
        raise RuntimeError(
            "Mesh Repair dependencies are missing. Install this node pack's "
            "requirements.txt with ComfyUI's Python and restart ComfyUI."
        ) from exc
    return trimesh, MeshData, RepairPolicy, RepairSession, evaluate, freeze_contract


def _snapshot(mesh):
    trimesh, MeshData, *_ = _dependencies()
    if not isinstance(mesh, trimesh.Trimesh):
        raise TypeError("Expected one TRIMESH (trimesh.Trimesh), not a Scene or a path")
    if len(mesh.vertices) > MAX_VERTICES or len(mesh.faces) > MAX_FACES:
        raise ValueError("Mesh Repair's CPU nodes accept at most 1,000,000 vertices/faces")
    return MeshData(mesh.vertices, mesh.faces)


def _contract(text):
    if not isinstance(text, str) or len(text.encode("utf-8")) > 32_768:
        raise ValueError("contract_json must be a JSON object of at most 32 KiB")

    def invalid_constant(value):
        raise ValueError(f"Non-finite JSON number is not allowed: {value}")

    def unique_keys(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError(f"Duplicate contract key is not allowed: {key}")
            value[key] = item
        return value

    value = json.loads(text, parse_constant=invalid_constant, object_pairs_hook=unique_keys)
    if not isinstance(value, dict):
        raise ValueError("contract_json must contain a JSON object")
    return value


def _reject_attributes(mesh):
    # MeshData deliberately transports triangle geometry, not asset attributes.
    # Reject before making a candidate rather than silently stripping a texture.
    if (getattr(mesh.visual, "kind", None) is not None
            or bool(getattr(mesh, "vertex_attributes", {}))
            or bool(getattr(mesh, "face_attributes", {}))):
        raise ValueError(
            "Geometry Cleanup accepts an untextured, uncolored mesh without custom "
            "vertex/face attributes. Place it BEFORE UV wrapping and texturing. "
            "Use Inspect for an attributed mesh; cleanup does not transfer attributes."
        )


def _copy_mesh(mesh):
    output = mesh.copy()
    # Older supported trimesh 4.x copies omit these two attribute maps.
    output.vertex_attributes = deepcopy(mesh.vertex_attributes)
    output.face_attributes = deepcopy(mesh.face_attributes)
    return output


def process_mesh(mesh, contract_json="{}", operation="inspect"):
    """Return an independent TRIMESH and revision-bound upstream evidence.

    Only exact cleanup and face orientation are exposed. No holes, components,
    cavities or thin features are selected for deletion or reconstruction.
    """
    if operation not in {"inspect", "clean", "orient", "clean_and_orient"}:
        raise ValueError("Unsupported cleanup operation")
    trimesh, _, RepairPolicy, RepairSession, evaluate, freeze_contract = _dependencies()
    original = _snapshot(mesh)
    if operation != "inspect":
        _reject_attributes(mesh)
    options = _contract(contract_json)
    policy = RepairPolicy(
        require_closed=options.get("require_closed", False),
        geometry_only=operation != "inspect",
        max_vertices=MAX_VERTICES,
        max_faces=MAX_FACES,
    )
    # This is the same contract validation and decision used by mesh_finalize.
    contract = freeze_contract(options, policy)
    session = RepairSession(original, backend="numpy", policy=policy)
    before = session.inspect()
    operations = {
        "inspect": (), "clean": ("clean",), "orient": ("orient",),
        "clean_and_orient": ("clean", "orient"),
    }[operation]
    for action in operations:
        event = session.apply(action)
        if event["status"] != "accepted":
            break  # A later success must not hide an earlier failed action.
    candidate = session.mesh
    evidence = evaluate(
        "comfy-" + original.fingerprint()[:24], len(session.events), session,
        original if operations else None, contract,
    )
    if operation == "inspect":
        output = _copy_mesh(mesh)
    else:
        output = trimesh.Trimesh(
            vertices=candidate.vertices.copy(), faces=candidate.faces.copy(),
            metadata=deepcopy(mesh.metadata), process=False,
        )
    if _snapshot(mesh).fingerprint() != original.fingerprint():
        raise RuntimeError("Input geometry changed during processing")
    if _snapshot(output).fingerprint() != evidence["fingerprint"]:
        raise RuntimeError("Output TRIMESH does not match the verified geometry")
    report = {
        "report_type": REPORT_TYPE,
        "mesh_repair_version": version("mesh-repair-mcp"),
        "operation": operation,
        "status": evidence["delivery"]["status"],
        "input_fingerprint": original.fingerprint(),
        "fingerprint": candidate.fingerprint(),
        "source_geometry_unchanged": True,
        "scope": "Declared triangle geometry checks in the input coordinate units",
        "attribute_handling": "copy preserved" if not operations else "geometry only; normals recomputed",
        "before": before,
        "after": session.inspect(),
        "events": deepcopy(session.events),
        "evidence": evidence,
    }
    report_json(report)  # Validate the object before exposing it to other nodes.
    return output, report


def report_json(report):
    return json.dumps(report, indent=2, sort_keys=True, allow_nan=False)


def validate_report(report):
    if not isinstance(report, dict) or report.get("report_type") != REPORT_TYPE:
        raise ValueError("Expected a report produced by a Mesh Repair node")
    status = report.get("status")
    evidence = report.get("evidence", {})
    verification = evidence.get("verification", {})
    checks = verification.get("checks", {})
    if (status not in STATUSES
            or evidence.get("delivery", {}).get("status") != status
            or evidence.get("fingerprint") != report.get("fingerprint")
            or verification.get("fingerprint") != report.get("fingerprint")
            or verification.get("status") not in {"pass", "unknown", "fail"}
            or not {"topology", "self_intersections"} <= set(checks)
            or any(c.get("status") not in {"pass", "fail", "unknown"} for c in checks.values())):
        raise ValueError("Mesh Repair report is incomplete or inconsistent")
    if status != "failed" and (
            verification["status"] == "fail"
            or any(c["status"] == "fail" for c in checks.values())
            or any(e.get("status") != "accepted" for e in report.get("events", []))):
        raise ValueError("A failed check/action cannot be passed as ready or needs_review")
    if status == "ready" and (
            verification["status"] != "pass"
            or any(c["status"] != "pass" for c in checks.values())
            or evidence["delivery"].get("review_reasons")):
        raise ValueError("Incomplete verification cannot be passed as ready")
    report_json(report)
    return status


def gate_mesh(mesh, report, allow_needs_review=False, review_note=""):
    status = validate_report(report)
    if _snapshot(mesh).fingerprint() != report["fingerprint"]:
        raise ValueError("Report belongs to different geometry; inspect this mesh again")
    if type(allow_needs_review) is not bool:
        raise ValueError("allow_needs_review must be a boolean")
    if status == "failed":
        raise ValueError("Mesh Repair gate blocked a failed result. Read the saved report.")
    if status == "needs_review" and (
            not allow_needs_review or not isinstance(review_note, str) or not review_note.strip()):
        raise ValueError(
            "Mesh Repair gate: needs_review. Review the report and mesh, then explicitly "
            "enable allow_needs_review and provide a review_note to continue."
        )
    approved = deepcopy(report)
    approved["gate"] = {
        "allowed": True,
        "original_status": status,
        "manual_review_override": status == "needs_review",
        "review_note": review_note.strip() if status == "needs_review" else "",
    }
    return _copy_mesh(mesh), approved


def save_report(report, output_directory, filename_prefix="mesh_report"):
    """Write a uniquely named report, never overwrite a prior workflow result."""
    validate_report(report)
    if not isinstance(filename_prefix, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", filename_prefix):
        raise ValueError("filename_prefix must be 1-64 letters/digits/underscores/hyphens, starting with a letter or digit")
    directory = Path(output_directory) / "meshrepair"
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", prefix=filename_prefix + "_", suffix=".json",
        dir=directory, delete=False,
    ) as handle:
        path = Path(handle.name)
        try:
            handle.write(report_json(report) + "\n")
        except Exception:
            path.unlink(missing_ok=True)
            raise
    return path


def demo_mesh(kind="dirty_closed_box"):
    """Small deterministic triangle fixtures; no downloads or model weights."""
    import numpy as np
    trimesh, *_ = _dependencies()
    box = trimesh.creation.box()
    if kind == "dirty_closed_box":
        return trimesh.Trimesh(
            vertices=np.vstack([box.vertices, [[0.125, 0.25, 0.375]]]),
            faces=np.vstack([box.faces, box.faces[:1]]), process=False,
        )
    if kind == "open_box":
        return trimesh.Trimesh(vertices=box.vertices, faces=box.faces[1:], process=False)
    if kind == "clean_closed_box":
        return box
    raise ValueError("Unknown fixture")
