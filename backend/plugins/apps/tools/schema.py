def params(required=(), **properties):
    return {"type": "OBJECT", "properties": properties, "required": list(required)}
