from app.api.routes.systems import _serialize_celestial_layout


def test_celestial_layout_preserves_positioned_star_planet_and_moon_rows() -> None:
    rows = [
        (40000001, "star", "Sun A0 (Blue Small)", None, None, None, 10.0, 20.0, 30.0),
        (40000002, "planet", "Planet (Barren)", 40000001, 1, None, 40.0, 50.0, 60.0),
        (40000003, "moon", "Moon", 40000002, 1, 1, 70.0, 80.0, 90.0),
    ]

    assert _serialize_celestial_layout(rows) == [
        {
            "celestial_id": 40000001,
            "kind": "star",
            "type_name": "Sun A0 (Blue Small)",
            "orbit_id": None,
            "celestial_index": None,
            "orbit_index": None,
            "position_x": 10.0,
            "position_y": 20.0,
            "position_z": 30.0,
        },
        {
            "celestial_id": 40000002,
            "kind": "planet",
            "type_name": "Planet (Barren)",
            "orbit_id": 40000001,
            "celestial_index": 1,
            "orbit_index": None,
            "position_x": 40.0,
            "position_y": 50.0,
            "position_z": 60.0,
        },
        {
            "celestial_id": 40000003,
            "kind": "moon",
            "type_name": "Moon",
            "orbit_id": 40000002,
            "celestial_index": 1,
            "orbit_index": 1,
            "position_x": 70.0,
            "position_y": 80.0,
            "position_z": 90.0,
        },
    ]


def test_celestial_layout_excludes_unsupported_or_unusable_rows() -> None:
    rows = [
        (1, "asteroid_belt", "Asteroid Belt", None, None, None, 1.0, 2.0, 3.0),
        (2, "planet", "Planet", None, 1, None, None, 2.0, 3.0),
        (3, "moon", "Moon", 2, 1, 1, 1.0, float("inf"), 3.0),
    ]

    assert _serialize_celestial_layout(rows) == []
    assert _serialize_celestial_layout([]) == []


def test_celestial_layout_centers_an_sde_star_without_coordinates() -> None:
    rows = [
        (40000001, "star", "Sun A0 (Blue Small)", None, None, None, None, None, None),
        (40000002, "planet", "Planet", 40000001, 1, None, 1.0, 2.0, 3.0),
    ]

    assert _serialize_celestial_layout(rows)[0] == {
        "celestial_id": 40000001,
        "kind": "star",
        "type_name": "Sun A0 (Blue Small)",
        "orbit_id": None,
        "celestial_index": None,
        "orbit_index": None,
        "position_x": 0.0,
        "position_y": 0.0,
        "position_z": 0.0,
    }
