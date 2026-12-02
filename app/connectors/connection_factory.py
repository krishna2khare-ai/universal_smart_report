
from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine

from app.schemas.source import DatabaseConnectionRequest


def create_database_engine(
    config: DatabaseConnectionRequest,
) -> Engine:

    if config.auth_mode == "windows" and config.engine != "mssql":
        raise ValueError(
            "Windows Authentication is currently supported only for SQL Server."
        )

    if config.auth_mode == "password" and not config.username:
        raise ValueError("Username is required for password authentication.")

    if config.engine == "mssql":

        query = {
            "driver": config.driver,
            "Encrypt": "yes" if config.encrypt else "no",
            "TrustServerCertificate": (
                "yes" if config.trust_server_certificate else "no"
            ),
        }

        if config.auth_mode == "windows":
            query["Trusted_Connection"] = "yes"

        url = URL.create(
            drivername="mssql+pyodbc",
            username=config.username if config.auth_mode == "password" else None,
            password=config.password if config.auth_mode == "password" else None,
            host=config.host,
            port=config.port,
            database=config.database,
            query=query,
        )

        connect_args = {"timeout": 10}

    elif config.engine == "mysql":

        url = URL.create(
            drivername="mysql+pymysql",
            username=config.username,
            password=config.password,
            host=config.host,
            port=config.port or 3306,
            database=config.database,
        )

        connect_args = {"connect_timeout": 10}

    elif config.engine == "postgresql":

        url = URL.create(
            drivername="postgresql+psycopg",
            username=config.username,
            password=config.password,
            host=config.host,
            port=config.port or 5432,
            database=config.database,
        )

        connect_args = {"connect_timeout": 10}

    else:
        raise ValueError("Unsupported database engine.")

    return create_engine(
        url,
        pool_pre_ping=True,
        connect_args=connect_args,
    )
