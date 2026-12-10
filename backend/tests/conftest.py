from sqlalchemy import BigInteger
from sqlalchemy.dialects.mysql import TINYINT
from sqlalchemy.ext.compiler import compiles


@compiles(TINYINT, "sqlite")
def _compile_tinyint(_: TINYINT, __: object, **___: object) -> str:
    return "INTEGER"


@compiles(BigInteger, "sqlite")
def _compile_bigint(_: BigInteger, __: object, **___: object) -> str:
    return "INTEGER"
