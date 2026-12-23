# ComfyUI Mesh Repair

Inspect generated triangle meshes, optionally clean a copy, and gate the next
workflow step using a report tied to that exact geometry. The nodes accept the
`TRIMESH` socket used by Hunyuan3D wrappers.

The repair and verification engine is
[Mesh Repair MCP](https://github.com/alphadl/mesh-repair-mcp), called directly
through its Python API. An MCP client, network service, model weights, GPU and
Blender are not needed for these nodes.

## Install

Version **0.1.0** is available on
[Comfy Registry](https://registry.comfy.org/publishers/alphadl/nodes/comfyui-meshrepair)
under publisher `alphadl`. With Comfy CLI configured for your ComfyUI installation:

```sh
comfy node install comfyui-meshrepair
```

For manual installation, clone this repository into your ComfyUI `custom_nodes` directory, install
`requirements.txt` with **the Python used by ComfyUI**, then restart ComfyUI.

```sh
git clone https://github.com/alphadl/ComfyUI-MeshRepair.git ComfyUI/custom_nodes/ComfyUI-MeshRepair
python -m pip install -r ComfyUI/custom_nodes/ComfyUI-MeshRepair/requirements.txt
```

For ComfyUI Windows Portable, run from its root:

```powershell
python_embeded\python.exe -m pip install -r ComfyUI\custom_nodes\ComfyUI-MeshRepair\requirements.txt
```

Dependencies are `mesh-repair-mcp>=0.6.0,<0.7`, `trimesh>=4.0,<5` and
`pillow>=10` (for copying textured inputs during inspection).
Nodes never install packages at runtime. The package can be renamed on disk;
its imports do not depend on the checkout directory name.

## Nodes

| Node | Behavior |
| --- | --- |
| **Inspect Mesh** | Checks triangle topology, intersections and the supplied contract. Returns an independent copy including its copyable appearance attributes. |
| **Geometry Cleanup** | Explicit optional exact cleanup and/or face orientation; verifies the candidate again. Accepts only meshes without UVs, textures, colors or custom vertex/face attributes. |
| **Save Mesh Report** | Saves JSON to `ComfyUI/output/meshrepair/` using a unique filename. Its report output can feed Gate so a failed run still has saved evidence. |
| **Verified Mesh Gate** | Requires a report matching the connected mesh. Blocks `failed`; blocks `needs_review` unless explicitly allowed with a review note. |
| **Mesh Repair Demo Fixture** | Creates a small clean, dirty or open box to try the nodes without generation models. |

The mesh-processing nodes also return the status and full report as `STRING`
sockets. The report contains before/after measurements, accepted or rejected
actions, verification coverage, search limits, fingerprints and review reasons.

## Workflow

Load [`templates/mesh_repair_demo.json`](templates/mesh_repair_demo.json) for a
model-free example. It creates a box with a duplicate face and an unused vertex,
then saves the original and cleaned reports. Cleanup produces **needs_review**:
the repair engine records that its shape-preservation check is sampled. It is
not silently promoted to ready.

For Hunyuan3D, insert the nodes **after shape generation/postprocessing and
before UV wrapping/texturing**:

1. Connect the generated `TRIMESH` to Inspect, or to Geometry Cleanup if you want
   its specific operations.
2. Connect the mesh and report to Gate, routing the report through Save Report
   first if you want evidence saved before a blocked run.
3. Connect Gate's mesh output to the existing UV wrapping, paint or export node.
4. If the result needs review, inspect the JSON and mesh. Only then enable the
   override and record what you reviewed. Save Gate's report output to retain
   that decision. Its status remains `needs_review`.

[`templates/hunyuan21_mesh_qa.json`](templates/hunyuan21_mesh_qa.json) is an
opt-in example for
[visualbruno/ComfyUI-Hunyuan3d-2-1](https://github.com/visualbruno/ComfyUI-Hunyuan3d-2-1).
It has the wrapper's generation prerequisites; choose an input image and your
installed checkpoints. It uses Inspect, a saved report and Gate before UV wrapping
and export.
The source workflow and tested scope are documented in
[`examples/hunyuan21.md`](examples/hunyuan21.md).

## Acceptance contract and scope

`contract_json` is validated by Mesh Repair MCP. The default requires a closed
mesh. For an intentionally open surface, use `{"require_closed": false}`.
An optional design contract can assert topology without guessing design intent:

```json
{
  "require_closed": true,
  "expected_components": 1,
  "expected_genus": 1,
  "expected_euler_characteristic": 0
}
```

This describes one closed surface with one handle, such as a collar with a
through-bore. Set the contract to your intended object; it is not a universal
quality preset. Dimensions and tolerances use the input mesh's coordinate
units. Search budgets such as `max_tests` and `max_broadphase_tests` can also be
specified using the upstream
[verification options](https://github.com/alphadl/mesh-repair-mcp/blob/main/docs/tools.md).

| Status | Meaning |
| --- | --- |
| `ready` | Declared geometry checks passed within the reported methods and limits. |
| `needs_review` | A required observation is incomplete, or a review reason remains. A smaller search budget may produce this result even for a valid mesh. |
| `failed` | A contract check failed or a requested repair was rejected/failed. Gate never overrides this. |

Cleanup removes exact duplicate/zero-area faces, exact duplicate vertices and
unused vertices, and can orient face winding. It does not fill holes, infer
which components should be deleted, remove inner shells, remesh or decimate.
It recomputes normals. Run it before adding appearance attributes; this release
does not transfer UVs, textures, colors or custom attributes through edits.
Inspection can check an attributed mesh without altering it. Each input must
be one `trimesh.Trimesh`, not a scene, file path or rigged asset.

Verification uses floating-point predicates and bounded searches. A ready
result is not a printability, exact-geometry, thickness, texture-quality or
manufacturing certificate. This CPU adapter limits each input to one million
vertices and one million faces; large meshes may exhaust verification budgets
and correctly remain `needs_review`.

## Run the geometry demo and tests

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python examples/run_geometry_demo.py --output demo-output
```

The demo requires a new output directory. It saves the original/candidate PLY,
before/after reports, an explicit fixture review decision and a real reopened
mesh check. Tests exercise actual repair, source preservation, a designed bore,
multiple components, attribute rejection, incomplete searches, stale reports,
node contracts and safe report filenames.

The model-free API prompt and gate cases were also executed through a real
ComfyUI **0.50.0 CPU** server (commit `0044fea85e9e7d1bfadddbcae4140d52c21fbdcc`).
The demo and ready gate completed, failed/uncertain gates stopped as intended,
and an explicit review override kept `needs_review` in the saved report.

Hunyuan model inference and the ComfyUI frontend require their own environment;
these portable tests do not claim to run either. See the upstream integration
notes for the exact workflow checks.

## Contributing

Include a small reproducible mesh or fixture and the contract that expresses
the intended result. Keep unknown and failed verdicts visible. A new repair
operation must preserve the input and document attribute handling. Run the
tests above and add a regression test for a changed decision or geometry path.

## Registry publishing

This repository is usable as a git-installed ComfyUI node pack. Its Registry
publisher is [alphadl](https://registry.comfy.org/publishers/alphadl).
The **Publish to Comfy Registry** Actions workflow runs the portable tests and
publishes the checked-out version only when manually dispatched on `main`.
It needs the publisher's key in the repository secret `REGISTRY_ACCESS_TOKEN`;
never commit a key. See the [official publishing guide](https://docs.comfy.org/registry/publishing).
Version **0.1.0** was published from commit
[`48ef620`](https://github.com/alphadl/ComfyUI-MeshRepair/commit/48ef620842ff71dfba49c6695b42033de55849c1)
by this [successful publishing run](https://github.com/alphadl/ComfyUI-MeshRepair/actions/runs/51389072427).
The Registry entry is available independently of the pending Manager catalog PR.
