import math
import ezdxf

from planner.schemas import Door, Fixture, RoomScene, Wall


def _wall_frame(wall: Wall) -> tuple[float, float, float, float, float]:
    dx = wall.end[0] - wall.start[0]
    dy = wall.end[1] - wall.start[1]
    length = wall.length or 1.0
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    return length, ux, uy, nx, ny


def _fixture_polygon(wall: Wall, fx: Fixture, ox: float, oy: float) -> list[tuple[float, float]]:
    _, ux, uy, nx, ny = _wall_frame(wall)
    local = [
        (fx.u_offset, 0.0),
        (fx.u_offset + fx.width, 0.0),
        (fx.u_offset + fx.width, fx.depth),
        (fx.u_offset, fx.depth),
    ]
    return [
        (
            ox + wall.start[0] + ux * u + nx * n,
            oy + wall.start[1] + uy * u + ny * n,
        )
        for u, n in local
    ]


def _draw_door(msp, wall: Wall, door: Door, ox: float, oy: float) -> None:
    _, ux, uy, nx, ny = _wall_frame(wall)

    def to_world(u: float, n: float) -> tuple[float, float]:
        return (
            ox + wall.start[0] + ux * u + nx * n,
            oy + wall.start[1] + uy * u + ny * n,
        )

    u0 = door.u_offset
    u1 = door.u_offset + door.width
    p_start = to_world(u0, 0.0)
    p_end = to_world(u1, 0.0)

    # Порог / проём на плане
    msp.add_line(p_start, p_end, dxfattribs={"layer": "A-DOOR"})

    # Направление открывания (внутрь/наружу) и сторона петель (лево/право)
    n_sign = 1.0 if door.swing.startswith("in_") else -1.0
    hinge_left = door.swing.endswith("_left")
    hinge_u = u0 if hinge_left else u1
    latch_u
import math
import ezdxf

from planner.schemas import Door, Fixture, RoomScene, Wall


def _wall_frame(wall: Wall) -> tuple[float, float, float, float, float]:
    dx = wall.end[0] - wall.start[0]
    dy = wall.end[1] - wall.start[1]
    length = wall.length or 1.0
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    return length, ux, uy, nx, ny


def _fixture_polygon(wall: Wall, fx: Fixture, ox: float, oy: float) -> list[tuple[float, float]]:
    _, ux, uy, nx, ny = _wall_frame(wall)
    local = [
        (fx.u_offset, 0.0),
        (fx.u_offset + fx.width, 0.0),
        (fx.u_offset + fx.width, fx.depth),
        (fx.u_offset, fx.depth),
    ]
    return [
        (
            ox + wall.start[0] + ux * u + nx * n,
            oy + wall.start[1] + uy * u + ny * n,
        )
        for u, n in local
    ]


def _draw_door(msp, wall: Wall, door: Door, ox: float, oy: float) -> None:
    _, ux, uy, nx, ny = _wall_frame(wall)

    def to_world(u: float, n: float) -> tuple[float, float]:
        return (
            ox + wall.start[0] + ux * u + nx * n,
            oy + wall.start[1] + uy * u + ny * n,
        )

    u0 = door.u_offset
    u1 = door.u_offset + door.width
    p_start = to_world(u0, 0.0)
    p_end = to_world(u1, 0.0)

    # Порог / проём на плане
    msp.add_line(p_start, p_end, dxfattribs={"layer": "A-DOOR"})

    # Направление открывания (внутрь/наружу) и сторона петель (лево/право)
    n_sign = 1.0 if door.swing.startswith("in_") else -1.0
    hinge_left = door.swing.endswith("_left")
    hinge_u = u0 if hinge_left else u1
    latch_u = u1 if hinge_left else u0

    hinge = to_world(hinge_u, 0.0)
    open_tip = to_world(hinge_u, n_sign * door.width)
    closed_tip = to_world(latch_u, 0.0)

    # Полотно двери в открытом положении
    msp.add_line(hinge, open_tip, dxfattribs={"layer": "A-DOOR-SWING"})

    # Дуга открывания на 90 градусов
    a1 = math.degrees(math.atan2(closed_tip[1] - hinge[1], closed_tip[0] - hinge[0]))
    a2 = math.degrees(math.atan2(open_tip[1] - hinge[1], open_tip[0] - hinge[0]))
    diff = (a2 - a1) % 360.0
    start_angle, end_angle = (a1, a2) if diff <= 180.0 else (a2, a1)

    msp.add_arc(
        center=hinge,
        radius=door.width,
        start_angle=start_angle,
        end_angle=end_angle,
        dxfattribs={"layer": "A-DOOR-SWING"},
    )


def export_variants_dxf(scene: RoomScene, out_path: str, gap: float = 1200.0) -> None:
    doc = ezdxf.new("R2018")
    msp = doc.modelspace()

    for name, color in [
        ("A-WALL", 7),
        ("A-DOOR", 6),
        ("A-DOOR-SWING", 8),
        ("A-WETZONE", 4),
        ("A-PLMB", 5),
        ("A-TEXT", 2),
    ]:
        if name not in doc.layers:
            doc.layers.add(name, color=color)

    walls_by_id = {w.id: w for w in scene.walls}
    all_x = [p[0] for w in scene.walls for p in (w.start, w.end)]
    all_y = [p[1] for w in scene.walls for p in (w.start, w.end)]
    room_w = (max(all_x) - min(all_x)) if all_x else 3000.0
    max_y = max(all_y) if all_y else 2500.0

    for idx, variant in enumerate(scene.variants):
        ox = idx * (room_w + gap)
        oy = 0.0

        # Заголовок варианта
        msp.add_text(
            f"{variant.variant_id}: {variant.title}",
            dxfattribs={"layer": "A-TEXT", "height": 140},
        ).set_placement((ox, oy + max_y + 250))

        # Контуры мокрых зон
        for wz in scene.wet_zones:
            pts = [(ox + p[0], oy + p[1]) for p in wz.polygon]
            msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "A-WETZONE"})

        # Стены
        for w in scene.walls:
            msp.add_line(
                (ox + w.start[0], oy + w.start[1]),
                (ox + w.end[0], oy + w.end[1]),
                dxfattribs={"layer": "A-WALL"},
            )

        # Двери и дуги открывания
        for door in scene.doors:
            wall = walls_by_id.get(door.wall_id)
            if wall:
                _draw_door(msp, wall, door, ox, oy)

        # Сантехника и мебель
        for fx in variant.fixtures:
            wall = walls_by_id.get(fx.wall_id)
            if not wall:
                continue
            pts = _fixture_polygon(wall, fx, ox, oy)
            msp.add_lwpolyline(pts, close=True, dxfattribs={"layer": "A-PLMB"})
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            msp.add_text(
                fx.type,
                dxfattribs={"layer": "A-TEXT", "height": 80},
            ).set_placement((cx - 120, cy - 30))

    doc.saveas(out_path)
