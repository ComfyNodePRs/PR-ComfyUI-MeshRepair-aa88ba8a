"""Real geometry and ComfyUI socket contracts; no model weights or mocks of repair."""

from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import numpy as np
import trimesh

from comfyui_meshrepair.core import demo_mesh, gate_mesh, process_mesh, save_report
from comfyui_meshrepair.nodes import NODE_CLASS_MAPPINGS, MeshRepairSaveReport


class GeometryTests(unittest.TestCase):
    def test_clean_closed_mesh_ready_and_input_independent(self):
        source = demo_mesh("clean_closed_box")
        vertices, faces = source.vertices.copy(), source.faces.copy()
        output, report = process_mesh(source, '{"require_closed": true, "expected_components": 1}')
        self.assertEqual(report["status"], "ready")
        self.assertIsNot(source, output)
        output.vertices[0] += 9
        np.testing.assert_array_equal(source.vertices, vertices)
        np.testing.assert_array_equal(source.faces, faces)

    def test_real_cleanup_removes_duplicate_face_and_unused_vertex(self):
        source = demo_mesh()
        vertices, faces = source.vertices.copy(), source.faces.copy()
        _, before = process_mesh(source, '{"require_closed": true}')
        output, report = process_mesh(source, '{"require_closed": true}', "clean_and_orient")
        self.assertEqual(before["status"], "failed")
        self.assertEqual(report["after"]["duplicate_faces"], 0)
        self.assertEqual(report["after"]["unused_vertices"], 0)
        self.assertEqual(len(output.faces), 12)
        self.assertEqual(report["status"], "needs_review")
        self.assertTrue(all(e["status"] == "accepted" for e in report["events"]))
        self.assertEqual(report["evidence"]["verification"]["checks"]["topology"]["status"], "pass")
        np.testing.assert_array_equal(source.vertices, vertices)
        np.testing.assert_array_equal(source.faces, faces)

    def test_geometry_readback_still_satisfies_closed_box_contract(self):
        output, report = process_mesh(demo_mesh(), '{"require_closed": true}', "clean_and_orient")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "candidate.ply"
            output.export(path)
            reopened = trimesh.load_mesh(path, process=False)
            _, readback = process_mesh(reopened, '{"require_closed": true, "expected_genus": 0}')
        self.assertEqual(readback["status"], "ready")
        self.assertEqual(report["status"], "needs_review")  # Readback does not rewrite the repair verdict.

    def test_open_mesh_not_automatically_filled(self):
        source = demo_mesh("open_box")
        output, report = process_mesh(source, '{"require_closed": true}', "clean_and_orient")
        self.assertEqual(report["status"], "failed")
        self.assertGreater(report["after"]["boundary_edges"], 0)
        self.assertEqual(len(output.faces), len(source.faces))
        with self.assertRaisesRegex(ValueError, "failed"):
            gate_mesh(output, report, True, "Still not acceptable")

    def test_designed_bore_and_two_components_are_preserved(self):
        collar = trimesh.creation.annulus(r_min=0.5, r_max=1.0, height=1.0, sections=8)
        output, report = process_mesh(collar,
            '{"require_closed": true, "expected_components": 1, "expected_genus": 1, "expected_euler_characteristic": 0}',
            "clean_and_orient")
        self.assertEqual(report["evidence"]["verification"]["checks"]["genus"]["status"], "pass")
        self.assertEqual(len(output.faces), len(collar.faces))
        other = demo_mesh("clean_closed_box")
        other.apply_translation([4, 0, 0])
        pair = trimesh.util.concatenate([demo_mesh("clean_closed_box"), other])
        _, report = process_mesh(pair, '{"require_closed": true, "expected_components": 2}', "clean_and_orient")
        self.assertEqual(report["after"]["num_components"], 2)
        self.assertEqual(report["evidence"]["verification"]["checks"]["components"]["status"], "pass")

    def test_inspection_preserves_color_and_cleanup_rejects_it(self):
        source = demo_mesh("clean_closed_box")
        source.visual.vertex_colors = [12, 100, 222, 255]
        output, _ = process_mesh(source)
        np.testing.assert_array_equal(source.visual.vertex_colors, output.visual.vertex_colors)
        with self.assertRaisesRegex(ValueError, "BEFORE UV"):
            process_mesh(source, operation="clean")

    def test_uv_and_custom_attributes_are_not_silently_dropped(self):
        from PIL import Image
        source = demo_mesh("clean_closed_box")
        material = trimesh.visual.material.PBRMaterial(baseColorTexture=Image.new("RGB", (2, 2), (17, 29, 53)))
        source.visual = trimesh.visual.texture.TextureVisuals(uv=np.zeros((len(source.vertices), 2)), material=material)
        output, _ = process_mesh(source)
        np.testing.assert_array_equal(output.visual.uv, source.visual.uv)
        self.assertEqual(output.visual.material.baseColorTexture.tobytes(), source.visual.material.baseColorTexture.tobytes())
        output.visual.material.baseColorTexture.putpixel((0, 0), (255, 255, 255))
        self.assertEqual(source.visual.material.baseColorTexture.getpixel((0, 0)), (17, 29, 53))
        with self.assertRaisesRegex(ValueError, "BEFORE UV"):
            process_mesh(source, operation="clean")
        source = demo_mesh("clean_closed_box")
        source.vertex_attributes["weights"] = np.ones(len(source.vertices))
        with self.assertRaisesRegex(ValueError, "attributes"):
            process_mesh(source, operation="clean")

    def test_attribute_maps_survive_older_trimesh_copy_behavior(self):
        source = demo_mesh("clean_closed_box")
        source.vertex_attributes["weights"] = np.arange(len(source.vertices), dtype=float)
        source.face_attributes["regions"] = np.arange(len(source.faces))
        current_copy = trimesh.Trimesh.copy

        def legacy_copy(mesh, *args, **kwargs):
            result = current_copy(mesh, *args, **kwargs)
            result.vertex_attributes = {}
            result.face_attributes = {}
            return result

        with patch.object(trimesh.Trimesh, "copy", legacy_copy):
            inspected, report = process_mesh(source)
            accepted, _ = gate_mesh(inspected, report)
        for mesh in (inspected, accepted):
            np.testing.assert_array_equal(mesh.vertex_attributes["weights"], source.vertex_attributes["weights"])
            np.testing.assert_array_equal(mesh.face_attributes["regions"], source.face_attributes["regions"])
        accepted.vertex_attributes["weights"][0] = -1
        accepted.face_attributes["regions"][0] = -1
        self.assertEqual(source.vertex_attributes["weights"][0], 0)
        self.assertEqual(inspected.face_attributes["regions"][0], 0)

    def test_limited_search_requires_explicit_review_without_changing_verdict(self):
        output, report = process_mesh(demo_mesh("clean_closed_box"), '{"max_broadphase_tests": 1}')
        self.assertEqual(report["status"], "needs_review")
        with self.assertRaisesRegex(ValueError, "needs_review"):
            gate_mesh(output, report)
        with self.assertRaisesRegex(ValueError, "needs_review"):
            gate_mesh(output, report, True, "")
        accepted, decision = gate_mesh(output, report, True, "Inspected the six box sides")
        self.assertEqual(decision["status"], "needs_review")
        self.assertEqual(decision["evidence"]["delivery"]["status"], "needs_review")
        self.assertTrue(decision["gate"]["manual_review_override"])
        self.assertNotIn("gate", report)
        self.assertIsNot(accepted, output)

    def test_gate_rejects_stale_missing_and_inconsistent_evidence(self):
        output, report = process_mesh(demo_mesh("clean_closed_box"))
        moved = output.copy()
        moved.apply_translation([1, 0, 0])
        with self.assertRaisesRegex(ValueError, "different geometry"):
            gate_mesh(moved, report)
        missing = deepcopy(report)
        missing["evidence"]["verification"]["checks"].pop("self_intersections")
        with self.assertRaises(ValueError):
            gate_mesh(output, missing)
        incomplete = deepcopy(report)
        incomplete["evidence"]["verification"]["checks"]["self_intersections"]["status"] = "unknown"
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            gate_mesh(output, incomplete)

    def test_rejected_action_is_not_hidden(self):
        _, report = process_mesh(demo_mesh(), operation="orient")
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["events"][0]["status"], "rejected")

    def test_invalid_contract_and_scene_are_rejected(self):
        for value in ('[]', '{"require_closed": "yes"}', '{"max_tests": NaN}', '{"invented": true}',
                      '{"require_closed": true, "require_closed": false}'):
            with self.subTest(value=value), self.assertRaises((ValueError, TypeError)):
                process_mesh(demo_mesh("clean_closed_box"), value)
        with self.assertRaises(TypeError):
            process_mesh(trimesh.Scene(demo_mesh()))


class NodeContractTests(unittest.TestCase):
    def test_node_entrypoint_does_not_depend_on_checkout_name(self):
        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("arbitrary_comfy_pack_name", root / "__init__.py",
            submodule_search_locations=[str(root)])
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        try:
            spec.loader.exec_module(module)
            self.assertEqual(set(module.NODE_CLASS_MAPPINGS), set(NODE_CLASS_MAPPINGS))
        finally:
            for key in list(sys.modules):
                if key == spec.name or key.startswith(spec.name + "."):
                    sys.modules.pop(key)

    def test_real_node_calls_and_report_output(self):
        fixture = NODE_CLASS_MAPPINGS["MeshRepairDemoMesh"]().make("clean_closed_box")[0]
        inspected = NODE_CLASS_MAPPINGS["MeshRepairInspect"]().inspect(fixture)
        self.assertEqual(len(inspected), len(NODE_CLASS_MAPPINGS["MeshRepairInspect"].RETURN_TYPES))
        gated = NODE_CLASS_MAPPINGS["MeshRepairGate"]().gate(inspected[0], inspected[1])
        self.assertEqual(gated[2], "ready")
        with tempfile.TemporaryDirectory() as directory:
            folder_paths = types.SimpleNamespace(get_output_directory=lambda: directory)
            with patch.dict(sys.modules, {"folder_paths": folder_paths}):
                a = MeshRepairSaveReport().save(gated[1], "verified")
                b = MeshRepairSaveReport().save(gated[1], "verified")
            a_path, b_path = Path(a["result"][1]), Path(b["result"][1])
            self.assertNotEqual(a_path, b_path)
            self.assertEqual(a_path.parent, Path(directory) / "meshrepair")
            self.assertEqual(json.loads(a_path.read_text())["status"], "ready")
            with self.assertRaises(ValueError):
                save_report(gated[1], directory, "../escape")


if __name__ == "__main__":
    unittest.main()
