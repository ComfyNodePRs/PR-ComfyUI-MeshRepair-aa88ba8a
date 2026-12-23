# Hunyuan3D-2.1 geometry QA example

Use this optional workflow with
[visualbruno/ComfyUI-Hunyuan3d-2-1](https://github.com/visualbruno/ComfyUI-Hunyuan3d-2-1)
and ComfyUI Mesh Repair installed. It follows the wrapper's shape-generation
path, then places an inspection and evidence gate before UV wrapping and export.

## Run in ComfyUI

1. Install the Hunyuan wrapper and its existing model/runtime dependencies.
2. Install ComfyUI Mesh Repair and its `requirements.txt`, then restart ComfyUI.
3. Load `templates/hunyuan21_mesh_qa.json`.
4. Choose an image in Load Image with Transparency and select your installed
   shape and VAE checkpoints. The saved checkpoint names are examples.
5. Queue the workflow. Read the JSON under `output/meshrepair/`. Gate blocks
   failed or uncertain results before UV wrapping. If manual review justifies
   continuing a `needs_review` result, enable its explicit override and fill in
   the review note; the verdict stays `needs_review`.

The graph is:

`Image + shape model + VAE → generated mesh → existing postprocess → Inspect → Gate → UV wrap → export`

Save Report lies on the report-to-Gate dependency so that evidence is written
before a blocked gate. A second report node records the gate decision when it
passes. Geometry Cleanup can replace Inspect if its exact cleanup/orientation
operations are desired, keeping the same four output sockets. It rejects
attributed inputs and must remain before UV/texturing.

The default acceptance contract only requires closed triangle geometry. It does
not assert a component count or genus that may be wrong for the generated
object. Change the contract when design intent is known. The verifier's bounded
intersection search may be incomplete on large meshes; that produces
`needs_review`, not a fabricated success.

## Compatibility and validation scope

The wrapper node names and sockets were checked against commit
`b93761b8c1d48e92d58280fe286d023603df71f7`. This example uses the registered
`Hy3D21MeshGenerator` name and the export node's current three outputs. It does
not require the Meshlib decimator used by some other wrapper examples.

Validate the graph and the included API prompt against a wrapper checkout:

```sh
python examples/validate_workflows.py --hunyuan-node-source ../ComfyUI-Hunyuan3d-2-1/nodes.py
```

This checks registered names, required API inputs, socket types and reciprocal
links. The model-free geometry demo separately executes the actual Mesh Repair
node methods and reopens the saved mesh. **These checks do not run Hunyuan model
inference, UV wrapping, the ComfyUI frontend or GPU kernels.** Run the full
workflow in a configured Hunyuan environment before claiming those are tested.

`examples/hunyuan21_mesh_qa_api.json` is the equivalent API-format prompt. Set
its image and checkpoint inputs before submitting it to a local ComfyUI server.
No prompt is automatically sent by this repository.
