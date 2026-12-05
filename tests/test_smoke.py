import theater


def test_package_imports() -> None:
    assert (theater.PROJECT_ROOT / "sql" / "schema.sql").is_file()
