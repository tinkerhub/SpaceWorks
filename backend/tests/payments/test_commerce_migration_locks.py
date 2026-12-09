from importlib import import_module

import pytest
from django.contrib.postgres.operations import AddConstraintNotValid, ValidateConstraint
from django.db import migrations


@pytest.mark.parametrize(
    "app,columns,index,add_check,validate_check",
    [
        (
            "machines", "0028_service_request_review_retry_cancellation",
            "0029_service_request_retry_index", "0030_service_request_copy_constraint",
            "0031_validate_service_request_copy_constraint",
        ),
        (
            "payments", "0017_late_capture_refund", "0018_late_capture_index",
            "0019_late_capture_constraint", "0020_validate_late_capture_constraint",
        ),
    ],
)
def test_commerce_schema_keeps_table_scans_out_of_initial_ddl(app, columns, index, add_check, validate_check):
    column_step, index_step, add_step, validate_step = (
        import_module(f"apps.{app}.migrations.{name}").Migration
        for name in (columns, index, add_check, validate_check)
    )
    assert not any(isinstance(operation, (migrations.AddIndex, migrations.AddConstraint)) for operation in column_step.operations)
    for operation in column_step.operations:
        if isinstance(operation, migrations.AddField):
            assert operation.field.null or operation.field.has_db_default()
            assert not operation.field.unique and not operation.field.db_index
            assert operation.field.get_internal_type() != "PositiveIntegerField"

    assert index_step.dependencies == [(app, columns)]
    assert index_step.atomic is False
    index_operation, = index_step.operations
    sql_operation, = index_operation.database_operations
    assert any("CREATE UNIQUE INDEX CONCURRENTLY" in statement for statement in sql_operation.sql)

    assert add_step.dependencies == [(app, index)]
    add_operation, = add_step.operations
    assert isinstance(add_operation, AddConstraintNotValid)
    assert validate_step.dependencies == [(app, add_check)]
    validate_operation, = validate_step.operations
    assert isinstance(validate_operation, ValidateConstraint)
    assert validate_operation.name == add_operation.constraint.name
