from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import JSONResponse

from app.services.session_manager import manager

router = APIRouter()


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.post("/decide")
async def decide(request: Request):
    try:
        raw = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"error": "MALFORMED_JSON"})

    try:
        result = await manager.submit(raw)
    except HTTPException as exc:
        detail = exc.detail
        if isinstance(detail, dict) and "error" in detail:
            return JSONResponse(status_code=exc.status_code, content=detail)
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": "INVALID_FIELD"},
        )

    if "__http_error__" in result:
        status = result.get("__status_code__", 400)
        return JSONResponse(
            status_code=status,
            content={"error": result["__http_error__"]},
        )

    return result
