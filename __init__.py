"""SongForge (ComfyUI Suno Extension): AI music nodes for ComfyUI, with Suno (official MCP server) and MozartAI backends."""

if __package__:  # loaded by ComfyUI as a package (the normal case)
    from .suno_ext.nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS
    from .suno_ext.routes import register as _register_routes
else:  # imported as a plain module, e.g. by pytest when the folder name has a hyphen (songforge-nodes)
    from suno_ext.nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS
    from suno_ext.routes import register as _register_routes

_register_routes()

WEB_DIRECTORY = "./web"

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
