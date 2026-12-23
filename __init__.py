"""ComfyUI entry point. Dependency imports are deferred until node execution."""

from .comfyui_meshrepair.nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS"]
