"""Tests for IFC semantic extraction and PostGIS semantic persistence."""

import types
from unittest.mock import MagicMock, patch

import ifcopenshell
import ifcopenshell.api
import pytest

from ifc2postgis import parser
from ifc2postgis.semantics import (
    extract_element_relations,
    extract_metadata,
    extract_semantics,
    extract_space_boundaries,
    find_host_global_id,
    find_space_global_id,
    find_storey_global_id,
)


@pytest.fixture
def semantic_ifc(tmp_path):
    model = ifcopenshell.file(schema="IFC4")
    project = model.create_entity("IfcProject", GlobalId="PROJ1", Name="Test Project")
    site = model.create_entity("IfcSite", GlobalId="SITE1", Name="Site")
    building = model.create_entity("IfcBuilding", GlobalId="BLDG1", Name="Building")
    storey = model.create_entity("IfcBuildingStorey", GlobalId="STOREY1", Name="Ground")
    space = model.create_entity(
        "IfcSpace", GlobalId="SPACE1", Name="WC - Male", LongName="Male Washroom",
        ObjectType="Toilet",
    )
    wall = model.create_entity(
        "IfcWall", GlobalId="WALL1", Name="Partition Wall",
        Description="GF partition", Tag="W-01", ObjectType="Interior",
    )
    opening = model.create_entity("IfcOpeningElement", GlobalId="OPEN1", Name="Door Opening")
    door = model.create_entity("IfcDoor", GlobalId="DOOR1", Name="WC Door")
    api = ifcopenshell.api

    api.run("aggregate.assign_object", model, products=[building], relating_object=site)
    api.run("aggregate.assign_object", model, products=[storey], relating_object=building)
    api.run("aggregate.assign_object", model, products=[space], relating_object=storey)
    api.run("spatial.assign_container", model, products=[wall], relating_structure=storey)
    api.run("feature.add_feature", model, feature=opening, element=wall)
    api.run("feature.add_filling", model, opening=opening, element=door)

    material = api.run("material.add_material", model, name="Concrete")
    api.run("material.assign_material", model, products=[wall], type="IfcMaterial", material=material)
    classification = api.run("classification.add_classification", model, classification="Uniclass")
    api.run(
        "classification.add_reference", model, products=[wall],
        identification="EF_25_10", name="Walls", classification=classification,
        is_lightweight=False,
    )
    pset = api.run("pset.add_pset", model, product=space, name="Pset_SpaceCommon")
    api.run("pset.edit_pset", model, pset=pset, properties={"Reference": "WC-01"})
    qto = api.run("pset.add_qto", model, product=space, name="Qto_SpaceBaseQuantities")
    api.run("pset.edit_qto", model, qto=qto, properties={"NetFloorArea": 12.5, "Height": 2.8})
    ps = api.run("pset.add_pset", model, product=door, name="Pset_DoorCommon")
    api.run("pset.edit_pset", model, pset=ps, properties={"FireRating": "EI30", "MaintenanceSchedule": "Annual"})
    ifc_map = model.create_entity(
        "IfcMapConversion", SourceCRS=project, TargetCRS=project,
        Eastings=12345.0, Northings=67890.0, OrthogonalHeight=0.0,
        XAxisAbscissa=1.0, XAxisOrdinate=0.0, Scale=1.0,
    )

    path = tmp_path / "semantic.ifc"
    model.write(str(path))
    return model, path, {
        "project": project, "site": site, "building": building, "storey": storey,
        "space": space, "wall": wall, "opening": opening, "door": door,
        "map_conversion": ifc_map,
    }


def test_extract_semantics_captures_psets_materials_and_classification(semantic_ifc):
    _, _, entities = semantic_ifc
    wall = entities["wall"]
    result = extract_semantics(wall)

    assert result["object_type"] == "Interior"
    assert result["description"] == "GF partition"
    assert result["tag"] == "W-01"
    assert result["material"] == "Concrete"
    assert result["classification_code"] == "EF_25_10"
    assert result["properties"]["ifc_class"] == "IfcWall"
    assert "Concrete" in result["properties"]["materials"]
    assert result["properties"]["classifications"][0]["code"] == "EF_25_10"

    space_result = extract_semantics(entities["space"])
    assert space_result["floor_area"] == pytest.approx(12.5)
    assert space_result["properties"]["psets"]["Pset_SpaceCommon"]["Reference"] == "WC-01"
    assert space_result["properties"]["psets"]["Qto_SpaceBaseQuantities"]["Height"] == pytest.approx(2.8)


def test_find_storey_space_and_host_global_ids(semantic_ifc):
    _, _, entities = semantic_ifc
    wall, door, opening, storey, space = (
        entities["wall"], entities["door"], entities["opening"],
        entities["storey"], entities["space"],
    )

    assert find_storey_global_id(wall) == storey.GlobalId
    assert find_storey_global_id(space) == storey.GlobalId
    assert find_space_global_id(wall) is None
    assert find_host_global_id(opening) == wall.GlobalId
    assert find_host_global_id(door) == wall.GlobalId


def test_extract_element_relations_and_space_boundaries(semantic_ifc):
    model, _, entities = semantic_ifc
    model.create_entity(
        "IfcRelSpaceBoundary", GlobalId="BOUND1",
        RelatingSpace=entities["space"],
        RelatedBuildingElement=entities["wall"],
        PhysicalOrVirtualBoundary="PHYSICAL",
        InternalOrExternalBoundary="INTERNAL",
        Description="Wall bounding WC",
    )

    relations = extract_element_relations(model)
    relation_types = {row["relation_type"] for row in relations}
    assert {
        "IfcRelAggregates", "IfcRelContainedInSpatialStructure",
        "IfcRelVoidsElement", "IfcRelFillsElement",
    }.issubset(relation_types)
    assert any(
        row["relation_type"] == "IfcRelContainedInSpatialStructure"
        and row["relating_global_id"] == "STOREY1"
        and row["related_global_id"] == "WALL1"
        for row in relations
    )

    boundaries = extract_space_boundaries(model)
    assert len(boundaries) == 1
    assert boundaries[0]["relating_space_global_id"] == "SPACE1"
    assert boundaries[0]["related_element_global_id"] == "WALL1"
    assert boundaries[0]["boundary_type"] == "PHYSICAL / INTERNAL"
    assert boundaries[0]["inner_boundary"] is True


def test_extract_metadata_includes_crs_and_map_conversion(semantic_ifc):
    model, _, _ = semantic_ifc
    metadata = extract_metadata(
        model, srid=4326, source_srid=32633,
        transform_json={"source_srid": 32633, "target_srid": 4326},
        classification_mode="auto", import_tag="BLDG-42",
    )
    assert metadata["source_crs"] == "EPSG:32633"
    assert metadata["target_srid"] == 4326
    assert metadata["transform_json"]["target_srid"] == 4326
    assert metadata["import_tag"] == "BLDG-42"
    assert metadata["map_conversion"][0]["eastings"] == pytest.approx(12345.0)


def test_process_ifc_persists_semantics_and_relationships(semantic_ifc):
    model, path, entities = semantic_ifc
    model.create_entity(
        "IfcRelSpaceBoundary", GlobalId="BOUND1",
        RelatingSpace=entities["space"],
        RelatedBuildingElement=entities["wall"],
        PhysicalOrVirtualBoundary="PHYSICAL",
        InternalOrExternalBoundary="INTERNAL",
    )
    model.write(str(path))

    class _FakeIterator:
        def initialize(self):
            return True

        def get(self):
            geometry = types.SimpleNamespace(verts=[0, 0, 0, 1, 0, 0, 1, 1, 0], faces=[0, 1, 2])
            return types.SimpleNamespace(product=entities["wall"], geometry=geometry)

        def next(self):
            return False

    fake_conn = MagicMock()
    inserted = []
    records = []

    def capture_insert(conn, schema, table, columns, rows, srid, page_size=100):
        inserted.append((table, columns, rows))

    def capture_records(conn, schema, table, columns, rows, conflict_column="global_id", page_size=100):
        records.append((table, columns, rows, conflict_column))

    with patch.object(parser, "connect", return_value=fake_conn), \
         patch.object(parser, "create_schema"), \
         patch.object(parser, "bulk_insert", side_effect=capture_insert), \
         patch.object(parser, "bulk_insert_records", side_effect=capture_records), \
         patch.object(parser.ifcopenshell.geom, "iterator", return_value=_FakeIterator()):
        parser.process_ifc(
            str(path), "postgresql://u:p@localhost/db", 4326, "public", False,
            transform=lambda wkt: wkt, source_srid=32633, asset_tag="BLDG-42",
            transform_json={"source_srid": 32633, "target_srid": 4326},
        )

    tables = {table: (columns, rows) for table, columns, rows in inserted}
    space_cols, space_rows = tables["ifc_space"]
    space_values = dict(zip(space_cols, space_rows[0]))
    assert space_values["room_type"] == "Restroom"
    assert space_values["storey_global_id"] == "STOREY1"
    assert space_values["parent_global_id"] == "STOREY1"
    assert space_values["raw_room_type"] is None
    assert space_values["is_room_type_override"] is False
    assert "Pset_SpaceCommon" in str(space_values["properties"].getquoted())
    assert space_values["asset_tag"] == "BLDG-42"

    mesh_cols, mesh_rows = tables["ifc_mesh"]
    mesh_values = dict(zip(mesh_cols, mesh_rows[0]))
    assert mesh_values["material"] == "Concrete"
    assert mesh_values["object_type"] == "Interior"
    assert mesh_values["tag"] == "W-01"
    assert mesh_values["storey_global_id"] == "STOREY1"
    assert mesh_values["properties"] is not None

    element_cols, element_rows = tables["ifc_elements"]
    element_values = [dict(zip(element_cols, row)) for row in element_rows]
    wall_row = next(row for row in element_values if row["global_id"] == "WALL1")
    assert wall_row["material"] == "Concrete"
    assert "EF_25_10" in str(wall_row["properties"].getquoted())
    wall_index = next(i for i, row in enumerate(element_rows) if row[0] == "WALL1")
    assert "POINT Z" in element_rows[wall_index][-1]

    asset_cols, asset_rows = tables["facility_assets"]
    asset_values = [dict(zip(asset_cols, row)) for row in asset_rows]
    assert any(row["global_id"] == "DOOR1" and row["asset_tag"] == "BLDG-42" for row in asset_values)

    record_tables = {table: (columns, rows, conflict) for table, columns, rows, conflict in records}
    assert len(record_tables["ifc_rel_space_boundary"][1]) == 1
    relation_rows = record_tables["ifc_element_relation"][1]
    assert any(row["relation_type"] == "IfcRelVoidsElement" for row in relation_rows)
    meta_cols, meta_rows, conflict = record_tables["ifc_import_metadata"]
    assert conflict == "key"
    metadata = {row["key"]: row["value"] for row in meta_rows}
    assert "EPSG:32633" in str(metadata["source_crs"].getquoted())
    assert "target_srid" in str(metadata["transform_json"].getquoted())
