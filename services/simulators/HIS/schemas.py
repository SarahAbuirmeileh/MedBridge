from typing import Literal, Optional
from pydantic import BaseModel, Field

# --------------------------------
# class definitions

class Patient(BaseModel):
    given: str = Field(min_length=1)
    family: str = Field(min_length=1)
    gender: Literal[
        "male", 
        "female"
        ]
    birth_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")

class Order(BaseModel):
    patient_id: str
    exam_code: Literal[
        "BRAIN-MR", 
        "BRAIN-CT"]
    priority: Literal[
        "routine", 
        "urgent"] = "routine"
    reason: Optional[str] = None
