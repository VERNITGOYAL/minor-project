from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.core.config import MAX_FILE_SIZE
from app.core.security import get_current_user
from app.database.models import User
from app.services.format_service import check_paper_format

router = APIRouter(
    prefix="/api/formats",
    tags=["Formats"],
)


@router.post("/check")
async def check_uploaded_paper_format(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    del current_user
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported.")

    content = await file.read(MAX_FILE_SIZE + 1)
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail="File size cannot exceed 50 MB.",
        )

    try:
        return check_paper_format(content)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
