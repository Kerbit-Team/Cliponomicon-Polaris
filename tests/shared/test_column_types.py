import pytest
from sqlalchemy import LargeBinary
from sqlalchemy.dialects import mysql

import app.bootstrap.models  # noqa: F401  (registers every model)
from app.shared.infrastructure.db.base import Base


@pytest.mark.unit
def test_no_image_is_kept_in_a_column_of_64_kb() -> None:
    binary = {
        f"{table.name}.{column.name}": column.type.compile(mysql.dialect())
        for table in Base.metadata.sorted_tables
        for column in table.columns
        if isinstance(column.type, LargeBinary)
    }

    assert "users.avatar_image" in binary
    assert set(binary.values()) == {"MEDIUMBLOB"}
