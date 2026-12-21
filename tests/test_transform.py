from ifc2postgis.parser import (
    verts_faces_to_multipolygon_wkt,
    verts_to_multipoint_wkt,
)
from ifc2postgis.transform import RigidTransform


def test_rigid_transform_translates_rotates_and_scales():
    transform = RigidTransform(
        dx=100.0,
        dy=-25.0,
        dz=3.0,
        rotation=90.0,
        scale=2.0,
        pivot=(0.0, 0.0, 0.0),
    )

    x, y, z = transform.apply(1.0, 0.0, 4.0)

    assert abs(x - 100.0) < 1e-9
    assert abs(y - (-23.0)) < 1e-9
    assert abs(z - 11.0) < 1e-9


def test_rigid_transform_rotates_around_pivot():
    transform = RigidTransform(rotation=90.0, pivot=(10.0, 5.0, 0.0))

    x, y, z = transform.apply(11.0, 5.0, 2.0)

    assert abs(x - 10.0) < 1e-9
    assert abs(y - 6.0) < 1e-9
    assert abs(z - 2.0) < 1e-9


def test_transform_wkt_applies_to_multipoint_and_multipolygon():
    transform = RigidTransform(dx=1.0, rotation=90.0)

    points = transform.transform_wkt("MULTIPOINT Z ((1 0 2), (2 0 3))")
    mesh = transform.transform_wkt(
        "MULTIPOLYGON Z (((0 0 0, 1 0 0, 1 1 0, 0 0 0)))"
    )

    assert points == "MULTIPOINT Z ((1 1 2), (1 2 3))"
    assert "1 0 0" in mesh
    assert "1 1 0" in mesh
    assert "0 1 0" in mesh


def test_parser_wkt_helpers_accept_rigid_transform():
    transform = RigidTransform(dx=10.0, dy=20.0)

    points = verts_to_multipoint_wkt(
        [0.0, 0.0, 0.0, 1.0, 1.0, 1.0], transform=transform
    )
    mesh = verts_faces_to_multipolygon_wkt(
        [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0],
        [0, 1, 2],
        transform=transform,
    )

    assert points == "MULTIPOINT Z ((10 20 0), (11 21 1))"
    assert "10 20 0" in mesh
    assert "11 20 0" in mesh
    assert "10 21 0" in mesh
