from uuid import uuid4

from sqlalchemy import BigInteger, DateTime, Integer, SmallInteger, Text
from sqlalchemy.dialects import mysql
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.sql.expression import ColumnElement


class Base(DeclarativeBase):
    pass


MYSQL_OPTIONS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_unicode_ci",
}
UTC_DATETIME = DateTime().with_variant(mysql.DATETIME(fsp=3), "mysql")
UINT = Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")
BIG_UINT = BigInteger().with_variant(mysql.BIGINT(unsigned=True), "mysql")
TINY_UINT = SmallInteger().with_variant(mysql.TINYINT(unsigned=True), "mysql")
MEDIUM_TEXT = Text().with_variant(mysql.MEDIUMTEXT(), "mysql")


def new_id() -> str:
    return str(uuid4())


class TimestampDefault(ColumnElement):
    """Dialect-specific server default for DATETIME(3) columns."""

    inherit_cache = False

    def __init__(self, *, on_update=False):
        self.on_update = on_update


@compiles(TimestampDefault)
def timestamp_default(element, compiler, **kw):
    return "CURRENT_TIMESTAMP"


@compiles(TimestampDefault, "mysql")
def mysql_timestamp_default(element, compiler, **kw):
    value = "CURRENT_TIMESTAMP(3)"
    return value + " ON UPDATE CURRENT_TIMESTAMP(3)" if element.on_update else value
