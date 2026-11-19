from pydantic import BaseModel


class PerformReq(BaseModel):
    case: str
