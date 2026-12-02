
from sqlalchemy import inspect
from sqlalchemy.engine import Engine


SYSTEM_SCHEMAS = {
    "information_schema",
    "sys",
    "mysql",
    "performance_schema",
    "pg_catalog",
}


def discover_database_schema(
    engine: Engine,
    schema_name: str | None = None,
) -> dict:

    inspector = inspect(engine)

    database_name = engine.url.database
    dialect = engine.dialect.name

    available_schemas = inspector.get_schema_names()

    if schema_name:
        if schema_name not in available_schemas:
            raise ValueError(
                f"Schema '{schema_name}' does not exist or is not accessible."
            )

        schemas_to_scan = [schema_name]

    else:
        schemas_to_scan = [
            name
            for name in available_schemas
            if name.lower() not in SYSTEM_SCHEMAS
        ]

    discovered_tables = []
    discovered_views = []

    total_columns = 0
    total_primary_keys = 0
    total_foreign_keys = 0
    total_indexes = 0

    for current_schema in schemas_to_scan:

        table_names = inspector.get_table_names(
            schema=current_schema
        )

        view_names = inspector.get_view_names(
            schema=current_schema
        )

        for object_type, object_names in [
            ("table", table_names),
            ("view", view_names),
        ]:

            for object_name in object_names:

                columns = inspector.get_columns(
                    object_name,
                    schema=current_schema,
                )

                column_details = []

                for column in columns:

                    column_details.append({
                        "name": column["name"],
                        "data_type": str(column["type"]),
                        "nullable": column.get("nullable"),
                        "default": (
                            str(column["default"])
                            if column.get("default") is not None
                            else None
                        ),
                        "autoincrement": column.get("autoincrement"),
                    })

                primary_key_info = inspector.get_pk_constraint(
                    object_name,
                    schema=current_schema,
                )

                foreign_keys = inspector.get_foreign_keys(
                    object_name,
                    schema=current_schema,
                )

                indexes = inspector.get_indexes(
                    object_name,
                    schema=current_schema,
                )

                primary_key_columns = (
                    primary_key_info.get("constrained_columns") or []
                )

                foreign_key_details = []

                for fk in foreign_keys:

                    foreign_key_details.append({
                        "name": fk.get("name"),
                        "columns": fk.get("constrained_columns") or [],
                        "referenced_schema": fk.get("referred_schema"),
                        "referenced_table": fk.get("referred_table"),
                        "referenced_columns": fk.get("referred_columns") or [],
                    })

                index_details = []

                for index in indexes:

                    index_details.append({
                        "name": index.get("name"),
                        "columns": index.get("column_names") or [],
                        "unique": index.get("unique"),
                    })

                object_details = {
                    "schema": current_schema,
                    "name": object_name,
                    "type": object_type,
                    "columns": column_details,
                    "primary_key": primary_key_columns,
                    "foreign_keys": foreign_key_details,
                    "indexes": index_details,
                }

                total_columns += len(column_details)
                total_primary_keys += len(primary_key_columns)
                total_foreign_keys += len(foreign_key_details)
                total_indexes += len(index_details)

                if object_type == "table":
                    discovered_tables.append(object_details)
                else:
                    discovered_views.append(object_details)

    return {
        "source_type": "database",
        "database_engine": dialect,
        "database_name": database_name,
        "discovery": {
            "schemas_discovered": len(schemas_to_scan),
            "tables_discovered": len(discovered_tables),
            "views_discovered": len(discovered_views),
            "columns_discovered": total_columns,
            "primary_key_columns_found": total_primary_keys,
            "foreign_key_relationships_found": total_foreign_keys,
            "indexes_found": total_indexes,
        },
        "schemas_scanned": schemas_to_scan,
        "tables": discovered_tables,
        "views": discovered_views,
        "status": "SUCCESS",
    }
