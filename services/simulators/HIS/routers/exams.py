from fastapi import APIRouter
from config import EXAMS

router = APIRouter()

#----------------------------------------------------------------

@router.get("/exams")
def exams():
    return [{"code": k, **v} for k, v in EXAMS.items()]
