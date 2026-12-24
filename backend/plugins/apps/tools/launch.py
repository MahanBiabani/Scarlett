from plugins.base import tool

from ..plugin import open_app


@tool(
    name="open_application",
    description=(
        "Opens an installed desktop application on the host machine by name, "
        "e.g. 'firefox', 'zen' or 'calculator'."
    ),
    parameters={
        "type": "OBJECT",
        "properties": {
            "app_name": {"type": "STRING", "description": "Name of the application."}
        },
        "required": ["app_name"],
    },
)
async def open_application(ctx, fc):
    query = str(fc.args.get("app_name") or "").strip()
    if not query:
        return "Tell me which application to open."
    return await open_app(query)
