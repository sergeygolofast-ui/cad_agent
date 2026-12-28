from pathlib import Path
import ezdxf

from planner.schemas import Point2D, RoomScene, Wall, WetZone


def _entity_points(entity) -> list[Point2D]:
    dxftype = entity.dxftype()
    if dxftype == "LWPOLYLINE":
        return [(float(p[0]), float(p[1])) for p in entity.get_points("xy")]
    if dxftype == "POLYLINE":
        return [(float(v.dxf.location.x), float(v.dxf.location.y)) for v in entity.vertices]
    if dxftype == "LINE":
        return [
            (float(entity.dxf.start.x), float(entity.dxf.start.y)),
            (float(entity.dxf.end.x), float(entity.dxf.end.y)),
        ]
    return []


def load_room_from_dxf(
    dxf_path: str | Path,
    room_id: str | None = None,
    wall_layers: tuple[str, ...] = ("WALLS", "A-WALL", "0"),
    wet_zone_layers: tuple[str, ...] = ("WET_ZONE", "WETZONES", "A-WETZONE"),
    default_height: float = 2700.0,
) -> RoomScene:
    path = Path(dxf_path)
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()

    wall_layer_set = {name.upper() for name in wall_layers}
    wet_layer_set = {name.upper() for name in wet_zone_layers}

    walls: list[Wall] = []
    wet_zones: list[WetZone] = []

    for entity in msp:
        layer = str(entity.dxf.layer).upper()
        pts = _entity_points(entity)
        if len(pts) < 2:
            continue

        if layer in wall_layer_set:
            if entity.dxftype() == "LINE":
                walls.append(Wall(id=f"W{len(walls) + 1}", start=pts[0], end=pts[1], height=default_height))
            else:
                closed = bool(getattr(entity, "closed", False) or getattr(entity, "is_closed", False))
                seg_count = len(pts) if closed else len(pts) - 1
                for i in range(seg_count):
                    p1, p2 = pts[i], pts[(i + 1) % len(pts)]
                    walls.append(Wall(id=f"W{len(walls) + 1}", start=p1, end=p2, height=default_height))

        if layer in wet_layer_set and len(pts) >= 3:
            wet_zones.append(WetZone(id=f"WZ{len(wet_zones) + 1}", polygon=pts))

    if not walls:
        raise ValueError(f"В файле {path} не найдено стен на слоях {wall_layers}.")

    return RoomScene(
        room_id=room_id or path.stem,
        walls=walls,
        wet_zones=wet_zones,
    )
