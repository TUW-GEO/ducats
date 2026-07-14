from pathlib import Path

from ducat.catalog import open_catalog, sync_product, sync_status
from ducat.extract import RegexExtractor
from ducat.registry import ProductConfig


def _make_product(data_dir: Path) -> ProductConfig:
    return ProductConfig(
        name="widgets",
        base_dir=str(data_dir),
        glob="*.dat",
        extractor=RegexExtractor(
            pattern=r"widget_(\d{14})_(\d{14})\.dat$",
            group_cols={},
            start_group=1,
            end_group=2,
        ),
        group_cols=[],
    )


def test_sync_product_creates_named_table(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "widget_20260101000000_20260101005959.dat").write_text("x")
    (data_dir / "widget_20260101010000_20260101015959.dat").write_text("x")

    product = _make_product(data_dir)
    con = open_catalog()
    count = sync_product(con, product)

    assert count == 2
    assert con.execute("SELECT count(*) FROM widgets").fetchone()[0] == 2


def test_sync_product_reflects_deletions(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    f1 = data_dir / "widget_20260101000000_20260101005959.dat"
    f1.write_text("x")
    (data_dir / "widget_20260101010000_20260101015959.dat").write_text("x")

    product = _make_product(data_dir)
    con = open_catalog()
    assert sync_product(con, product) == 2

    f1.unlink()
    assert sync_product(con, product) == 1


def test_catalog_persists_across_connections(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "widget_20260101000000_20260101005959.dat").write_text("x")
    db_path = str(tmp_path / "catalog.duckdb")

    product = _make_product(data_dir)
    con1 = open_catalog(db_path)
    sync_product(con1, product)
    con1.close()

    # Fresh connection, same file, no sync call — table should already be there.
    con2 = open_catalog(db_path)
    assert con2.execute("SELECT count(*) FROM widgets").fetchone()[0] == 1
    con2.close()


def test_sync_status_reports_last_sync(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "widget_20260101000000_20260101005959.dat").write_text("x")

    product = _make_product(data_dir)
    con = open_catalog()
    assert sync_status(con) == []

    sync_product(con, product)
    rows = sync_status(con)
    assert len(rows) == 1
    name, synced_at, row_count = rows[0]
    assert name == "widgets"
    assert row_count == 1
    assert synced_at is not None
