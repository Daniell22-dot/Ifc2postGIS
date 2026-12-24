"""
Unit tests for ifc2postgis database module.

Tests the PostgreSQL connection handling, table creation, and row insertion logic.
"""

import sys
import types

import pytest

from unittest.mock import MagicMock, patch

from ifc2postgis.database import (
    connect,
    create_schema,
    insert_site,
    insert_building,
    insert_storey,
    insert_space,
    insert_facility_assets,
    _insert_row,
    _apply_rotation,
    get_transform_function,
)


@patch("ifc2postgis.database.psycopg2.connect")
def test_connect(mock_connect):
    """connect() should open a valid psycopg2 connection."""
    mock_connect.return_value = MagicMock()
    
    result = connect("postgresql://user:pass@host:5432/db")
    
    mock_connect.assert_called_once_with("postgresql://user:pass@host:5432/db")
    assert result is not None


@patch("ifc2postgis.database.psycopg2.connect")
def test_create_schema_no_drop(mock_connect):
    """create_schema should create tables without dropping when drop=False."""
    mock_conn = MagicMock()
    mock_connect.return_value = mock_conn
    
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    
    from ifc2postgis.database import create_schema
    
    create_schema(
        conn=mock_conn,
        schema="public",
        srid=4326,
        drop=False,
    )
    
    # Verify tables were created (check execute was called)
    assert mock_cursor.execute.called


@patch("ifc2postgis.database.psycopg2.connect")
def test_create_schema_with_drop(mock_connect):
    """create_schema should drop tables first when drop=True."""
    mock_conn = MagicMock()
    mock_connect.return_value = mock_conn
    
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    
    from ifc2postgis.database import create_schema
    
    create_schema(
        conn=mock_conn,
        schema="public",
        srid=4326,
        drop=True,
    )
    
    # Verify drop statements were executed
    assert mock_cursor.execute.called


@patch("ifc2postgis.database.psycopg2.connect")
def test_insert_site(mock_connect):
    """insert_site should insert a row into ifc_site table."""
    mock_conn = MagicMock()
    mock_connect.return_value = mock_conn
    
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    
    from ifc2postgis.database import insert_site
    
    insert_site(
        conn=mock_conn,
        schema="public",
        srid=4326,
        global_id="SITE001",
        name="Test Site",
        wkt="MULTIPOINT Z (0 0 0)",
        transform=lambda w: w,
    )
    
    # Verify cursor.execute was called
    assert mock_cursor.execute.called


@patch("ifc2postgis.database.psycopg2.connect")
def test_insert_building(mock_connect):
    """insert_building should insert a row into ifc_building table."""
    mock_conn = MagicMock()
    mock_connect.return_value = mock_conn
    
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    
    from ifc2postgis.database import insert_building
    
    insert_building(
        conn=mock_conn,
        schema="public",
        srid=4326,
        global_id="BUILDING001",
        name="Test Building",
        site_global_id="SITE001",
        wkt="MULTIPOINT Z (0 0 0)",
        transform=lambda w: w,
    )
    
    assert mock_cursor.execute.called


@patch("ifc2postgis.database.psycopg2.connect")
def test_insert_storey(mock_connect):
    """insert_storey should insert a row into ifc_storey table."""
    mock_conn = MagicMock()
    mock_connect.return_value = mock_conn
    
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    
    from ifc2postgis.database import insert_storey
    
    insert_storey(
        conn=mock_conn,
        schema="public",
        srid=4326,
        global_id="STOREY001",
        name="Ground Floor",
        elevation=0.0,
        building_global_id="BUILDING001",
        wkt="MULTIPOINT Z (0 0 0)",
        transform=lambda w: w,
    )
    
    assert mock_cursor.execute.called


@patch("ifc2postgis.database.psycopg2.connect")
def test_insert_space(mock_connect):
    """insert_space should insert a row into ifc_space table."""
    mock_conn = MagicMock()
    mock_connect.return_value = mock_conn
    
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    
    from ifc2postgis.database import insert_space
    
    insert_space(
        conn=mock_conn,
        schema="public",
        srid=4326,
        global_id="SPACE001",
        name="Test Space",
        long_name="Reception Area",
        storey_global_id="STOREY001",
        wkt="MULTIPOINT Z (0 0 0)",
        transform=lambda w: w,
    )
    
    assert mock_cursor.execute.called


@patch("ifc2postgis.database.psycopg2.connect")
def test_insert_row_no_wkt(mock_connect):
    """_insert_row should insert row without geometry when wkt is None."""
    mock_conn = MagicMock()
    mock_connect.return_value = mock_conn
    
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    
    from ifc2postgis.database import _insert_row
    
    _insert_row(
        conn=mock_conn,
        schema="public",
        table="ifc_site",
        columns=["global_id", "name"],
        values=["SITE001", "Test Site"],
        wkt=None,
        srid=4326,
        transform=lambda w: w,
    )
    
    # Should execute without geometry column
    assert mock_cursor.execute.called


@patch("ifc2postgis.database.psycopg2.connect")
def test_insert_row_with_wkt(mock_connect):
    """_insert_row should insert row with geometry when wkt is provided."""
    mock_conn = MagicMock()
    mock_connect.return_value = mock_conn
    
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor
    
    from ifc2postgis.database import _insert_row
    
    _insert_row(
        conn=mock_conn,
        schema="public",
        table="ifc_site",
        columns=["global_id", "name"],
        values=["SITE001", "Test Site"],
        wkt="MULTIPOINT Z (0 0 0)",
        srid=4326,
        transform=lambda w: w,
    )
    
    # Should execute with ST_GeomFromText
    assert mock_cursor.execute.called

@patch("ifc2postgis.database.psycopg2.connect")
def test_insert_mesh(mock_connect):
    """insert_mesh should insert a row into the ifc_mesh table."""
    mock_conn = MagicMock()
    mock_connect.return_value = mock_conn
    mock_conn.cursor.return_value = MagicMock()

    from ifc2postgis.database import insert_mesh

    insert_mesh(
        conn=mock_conn,
        schema="public",
        srid=4326,
        global_id="MESH001",
        ifc_type="IfcWall",
        name="Wall",
        storey_global_id="STOREY001",
        wkt="MULTIPOLYGON Z (((0 0 0, 1 0 0, 1 1 0, 0 0 0)))",
    )

    assert mock_conn.cursor.return_value.execute.called


@patch("ifc2postgis.database.psycopg2.connect")
def test_insert_pointcloud(mock_connect):
    """insert_pointcloud should insert a row into the ifc_pointcloud table."""
    mock_conn = MagicMock()
    mock_connect.return_value = mock_conn
    mock_conn.cursor.return_value = MagicMock()

    from ifc2postgis.database import insert_pointcloud

    insert_pointcloud(
        conn=mock_conn,
        schema="public",
        srid=4326,
        global_id="PC001",
        ifc_type="IfcWall",
        name="Wall",
        storey_global_id="STOREY001",
        wkt="MULTIPOINT Z ((0 0 0), (1 0 0))",
    )

    assert mock_conn.cursor.return_value.execute.called


@patch("ifc2postgis.database.execute_values")
def test_bulk_insert_batches(mock_execute_values):
    """bulk_insert should batch rows and use ST_GeomFromText in the template."""
    mock_conn = MagicMock()
    mock_conn.cursor.return_value = MagicMock()

    from ifc2postgis.database import bulk_insert

    rows = [("g{0}".format(i), "IfcWall", "w", "s", "MULTIPOINT Z ((0 0 0))") for i in range(250)]
    bulk_insert(
        conn=mock_conn,
        schema="public",
        table="ifc_pointcloud",
        columns=["global_id", "ifc_type", "name", "storey_global_id"],
        rows=rows,
        srid=4326,
        page_size=100,
    )

    # 250 rows split into 100 / 100 / 50.
    assert mock_execute_values.call_count == 3
    first = mock_execute_values.call_args_list[0]
    query = first[0][1]
    template = first[1]["template"]
    assert '"public"."ifc_pointcloud"' in query
    assert "ON CONFLICT (global_id) DO NOTHING" in query
    assert "ST_GeomFromText(%s, 4326)" in template
    assert len(first[0][2]) == 100


def test_bulk_insert_empty_does_nothing():
    """bulk_insert should not touch the connection when there are no rows."""
    mock_conn = MagicMock()

    from ifc2postgis.database import bulk_insert

    bulk_insert(mock_conn, "public", "ifc_mesh", ["global_id"], [], 4326)
    mock_conn.cursor.assert_not_called()


def test_apply_rotation_multipoint_z():
    """Rotating MULTIPOINT Z keeps every vertex and the Z values."""
    wkt = "MULTIPOINT Z ((1 0 3), (0 2 5))"
    assert _apply_rotation(wkt, 90) == "MULTIPOINT Z ((0 1 3), (-2 0 5))"


def test_apply_rotation_multipolygon_z_and_ewkt():
    """Rotation preserves polygon structure and strips any SRID prefix."""
    wkt = "SRID=4326;MULTIPOLYGON Z (((1 0 2, 0 1 2, 0 0 2, 1 0 2)))"
    assert _apply_rotation(wkt, 90) == (
        "MULTIPOLYGON Z (((0 1 2, -1 0 2, 0 0 2, 0 1 2)))"
    )


def test_get_transform_function_identity():
    """Local or matching SRIDs with no rotation keep WKT untouched."""
    wkt = "MULTIPOINT Z ((1 2 3))"
    assert get_transform_function(0, 4326)(wkt) == wkt
    assert get_transform_function(4326, 4326)(wkt) == wkt


def test_get_transform_function_reprojects_all_3d_vertices():
    """CRS transformation and rotation apply to every WKT vertex."""
    fake_transformer = MagicMock()
    fake_transformer.transform.side_effect = lambda x, y: (x + 100, y + 200)
    fake_pyproj = types.ModuleType("pyproj")
    fake_pyproj.Transformer = MagicMock()
    fake_pyproj.Transformer.from_crs.return_value = fake_transformer

    with patch.dict(sys.modules, {"pyproj": fake_pyproj}):
        transform = get_transform_function(4326, 3857, rotation_angle=90)
        result = transform("MULTIPOINT Z ((1 0 3), (0 2 5))")

    assert result == "MULTIPOINT Z ((100 201 3), (98 200 5))"
    assert len(fake_transformer.transform.call_args_list) == 2
    first_x, first_y = fake_transformer.transform.call_args_list[0][0]
    second_x, second_y = fake_transformer.transform.call_args_list[1][0]
    assert first_x == pytest.approx(0.0)
    assert first_y == pytest.approx(1.0)
    assert second_x == pytest.approx(-2.0)
    assert second_y == pytest.approx(0.0)


def test_get_transform_function_requires_pyproj_for_crs_change():
    """Differing non-zero SRIDs fail loudly when pyproj is unavailable."""
    with patch.dict(sys.modules, {"pyproj": None}):
        with pytest.raises(RuntimeError, match="pyproj"):
            get_transform_function(4326, 3857)


def test_insert_site_columns_match_schema():
    """insert_site must not reference columns absent from ifc_site."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor

    insert_site(
        conn=mock_conn,
        schema="public",
        srid=4326,
        global_id="SITE001",
        name="Test Site",
        wkt="MULTIPOINT Z ((0 0 0))",
    )

    statement = str(mock_cursor.execute.call_args[0][0])
    assert "asset_tag" not in statement


def test_insert_facility_assets_columns_match_schema():
    """insert_facility_assets must add geom only through ST_GeomFromText."""
    mock_conn = MagicMock()
    mock_cursor = MagicMock()
    mock_conn.cursor.return_value = mock_cursor

    insert_facility_assets(
        conn=mock_conn,
        schema="public",
        srid=4326,
        global_id="ASSET001",
        ifc_type="IfcDoor",
        name="Door",
        element_type="Door",
        room_global_id="SPACE001",
        floor_area=None,
        orientation_angle=0.0,
        asset_tag="D-1",
        maintenance_schedule=None,
        geom_wkt="POINT Z (0 0 0)",
    )

    statement = str(mock_cursor.execute.call_args[0][0])
    assert "Identifier('geom')" not in statement
    assert "ST_GeomFromText(%s, %s)" in statement
