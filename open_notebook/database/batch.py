"""Multi-statement SurrealQL with every statement's result checked.

`repo_query` returns the first statement's result only, and a later statement
that fails goes unnoticed. `repo_query_all` runs the statements on one
connection and returns one result per statement, raising if any of them
failed. Use it for scripts (`LET` … `FOR` …, `BEGIN` … `COMMIT`).
"""

from typing import Any, Dict, List, Optional

from loguru import logger

from open_notebook.database.repository import db_connection, parse_record_ids
from open_notebook.exceptions import DatabaseOperationError


async def repo_query_all(
    query_str: str, vars: Optional[Dict[str, Any]] = None
) -> List[Any]:
    """Run a multi-statement query; return each statement's result in order."""
    async with db_connection() as connection:
        response = await connection.query_raw(query_str, vars or {})
    if not isinstance(response, dict):
        raise DatabaseOperationError("Unexpected response from the database")
    if response.get("error"):
        error = response["error"]
        message = error.get("message") if isinstance(error, dict) else str(error)
        logger.debug(f"Query failed: {message}")
        raise DatabaseOperationError(str(message))
    statements = response.get("result") or []
    results: List[Any] = []
    for statement in statements:
        if isinstance(statement, dict) and statement.get("status") == "ERR":
            message = str(statement.get("result"))
            logger.debug(f"Statement failed: {message}")
            raise DatabaseOperationError(message)
        value = statement.get("result") if isinstance(statement, dict) else statement
        results.append(parse_record_ids(value))
    return results
