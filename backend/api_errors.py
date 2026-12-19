"""JSON error responses shared by the flowchart routes."""

from fastapi.responses import JSONResponse

from flowchart import CodeSyntaxError, FlowchartError, FlowchartTooComplex


def flowchart_error_response(exc: FlowchartError) -> JSONResponse:
    """400 for a syntax error (with line/column), 422 for code that is too complex."""
    if isinstance(exc, CodeSyntaxError):
        return JSONResponse(status_code=400, content={"error": "syntax_error", **exc.to_dict()})
    if isinstance(exc, FlowchartTooComplex):
        return JSONResponse(status_code=422, content={"error": "too_complex", "message": str(exc)})
    raise exc  # pragma: no cover - no other FlowchartError subclasses exist
