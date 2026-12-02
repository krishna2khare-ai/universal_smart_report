from pydantic import BaseModel, Field
from app.schemas.source import DatabaseConnectionRequest


class PatientRetrievalRequest(BaseModel):
    connection: DatabaseConnectionRequest
    patient_identifier: str = Field(min_length=1, max_length=256)
    max_records: int = Field(default=1000, ge=1, le=5000)
