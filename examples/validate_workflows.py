#!/usr/bin/env python3
"""Validate links and current node contracts without importing Hunyuan/GPU code.

This is a structural check, not a model inference or frontend execution test.
"""

import argparse
import ast
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from comfyui_meshrepair.nodes import NODE_CLASS_MAPPINGS


def node_contracts(hunyuan_source=None):
    contracts = {}
    for name, cls in NODE_CLASS_MAPPINGS.items():
        schema = cls.INPUT_TYPES()
        inputs = {k: (v[0] if isinstance(v[0], str) else "COMBO")
                  for group in ("required", "optional") for k, v in schema.get(group, {}).items()}
        contracts[name] = {"inputs": inputs, "required": set(schema["required"]),
                           "outputs": cls.RETURN_TYPES}
    if hunyuan_source is None:
        return contracts
    tree = ast.parse(Path(hunyuan_source).read_text(encoding="utf-8"))
    registered = set()
    for item in tree.body:
        if isinstance(item, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "NODE_CLASS_MAPPINGS" for t in item.targets):
            registered = {ast.literal_eval(k) for k in item.value.keys}
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef) or cls.name not in registered:
            continue
        outputs, inputs, required = None, {}, set()
        for item in cls.body:
            if isinstance(item, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "RETURN_TYPES" for t in item.targets):
                outputs = ast.literal_eval(item.value)
            if isinstance(item, ast.FunctionDef) and item.name == "INPUT_TYPES":
                for returned in ast.walk(item):
                    if not isinstance(returned, ast.Return) or not isinstance(returned.value, ast.Dict):
                        continue
                    for group_key, group in zip(returned.value.keys, returned.value.values):
                        group_name = ast.literal_eval(group_key)
                        if group_name not in ("required", "optional"):
                            continue
                        for key, value in zip(group.keys, group.values):
                            name = ast.literal_eval(key)
                            first = value.elts[0]
                            inputs[name] = first.value if isinstance(first, ast.Constant) and isinstance(first.value, str) else "COMBO"
                            if group_name == "required":
                                required.add(name)
        if outputs is not None:
            contracts[cls.name] = {"inputs": inputs, "required": required, "outputs": outputs}
    return contracts


def validate_ui(workflow, contracts):
    nodes = {n["id"]: n for n in workflow["nodes"]}
    if len(nodes) != len(workflow["nodes"]):
        raise ValueError("Duplicate node IDs")
    links = {link[0]: link for link in workflow["links"]}
    if len(links) != len(workflow["links"]):
        raise ValueError("Duplicate link IDs")
    for node in nodes.values():
        contract = contracts[node["type"]]
        if tuple(o["type"] for o in node["outputs"]) != tuple(contract["outputs"]):
            raise ValueError(f"Output contract mismatch: {node['type']}")
        for slot in node["inputs"]:
            if contract["inputs"].get(slot["name"]) != slot["type"]:
                raise ValueError(f"Input contract mismatch: {node['type']}.{slot['name']}")
            if slot["link"] is not None and slot["link"] not in links:
                raise ValueError("Missing link")
    for link_id, from_id, from_slot, to_id, to_slot, kind in links.values():
        origin, target = nodes[from_id], nodes[to_id]
        out, inp = origin["outputs"][from_slot], target["inputs"][to_slot]
        if out["type"] != kind or inp["type"] != kind:
            raise ValueError("Link socket types do not match")
        if inp["link"] != link_id or link_id not in out["links"]:
            raise ValueError("Link references are not reciprocal")
    if workflow["last_node_id"] < max(nodes) or workflow["last_link_id"] < max(links):
        raise ValueError("Workflow counters are stale")


def validate_prompt(prompt, contracts):
    for key, node in prompt.items():
        contract = contracts[node["class_type"]]
        inputs = node["inputs"]
        if not contract["required"] <= set(inputs) or set(inputs) - set(contract["inputs"]):
            raise ValueError(f"API prompt required inputs mismatch: {key}")
        for name, value in inputs.items():
            expected = contract["inputs"][name]
            if isinstance(value, list):
                source, index = value
                actual = contracts[prompt[str(source)]["class_type"]]["outputs"][index]
                if expected != actual:
                    raise ValueError(f"API prompt socket mismatch: {key}.{name}")
            elif expected not in {"STRING", "INT", "FLOAT", "BOOLEAN", "COMBO"}:
                raise ValueError(f"Missing connection: {key}.{name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hunyuan-node-source", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    contracts = node_contracts(args.hunyuan_node_source)
    for name in ("mesh_repair_demo", "hunyuan21_mesh_qa"):
        if name.startswith("hunyuan") and args.hunyuan_node_source is None:
            continue
        validate_ui(json.loads((root / "templates" / (name + ".json")).read_text()), contracts)
        validate_prompt(json.loads((root / "examples" / (name + "_api.json")).read_text()), contracts)
        print(f"{name}: UI graph and API prompt match node socket contracts")


if __name__ == "__main__":
    main()
