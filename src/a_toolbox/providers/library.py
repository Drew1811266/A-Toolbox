"""Local readers load optional engines only for the requested operation."""


def run(operation, source, output, arguments, context):
    if operation == "asset_inspect":
        from .inspection import run
    elif operation == "document_extract":
        from .cited_pdf import run
    elif operation == "asset_search":
        from .asset_search import run
    else:
        raise ValueError("Unknown library operation.")
    return run(operation, source, output, arguments, context)
