
from typing import Literal, Optional

from pydantic import BaseModel, Field


class DatabaseConnectionRequest(BaseModel):
    engine: Literal["mssql", "mysql", "postgresql"]

    host: str = "localhost"
    port: Optional[int] = None

    database: str = Field(min_length=1, max_length=128)

    username: Optional[str] = None
    password: Optional[str] = None

    # SQL Server supports Windows Authentication.
    auth_mode: Literal["password", "windows"] = "password"

    # SQL Server ODBC driver.
    driver: str = "ODBC Driver 18 for SQL Server"

    # Optional schema restriction.
    schema_name: Optional[str] = None

    # SQL Server connection security.
    encrypt: bool = True
    trust_server_certificate: bool = False
