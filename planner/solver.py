from planner.schemas import Door, Fixture, LayoutVariant, PipeStub, Point2D, RoomScene, Wall, WetZone


import math

def _point_in_polygon(pt: Point2D, poly: list[Point2D]) -> bool:
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-12) + x1):
            inside = not inside
    return inside


def _wall_frame(wall: Wall) -> tuple[float, float, float, float, float]:
    dx = wall.end[0] - wall.start[0]
    dy = wall.end[1] - wall.start[1]
    length = wall.length or 1.0
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    return length, ux, uy, nx, ny


def _local_rect_to_world(wall: Wall, u0: float, u1: float, n0: float, n1: float) -> list[Point2D]:
    _, ux, uy, nx, ny = _wall_frame(wall)
    corners = [(u0, n0), (u1, n0), (u1, n1), (u0, n1)]
    return [
        (wall.start[0] + ux * u + nx * n, wall.start[1] + uy * u + ny * n)
        for u, n in corners
    ]


def _fixture_footprint_points(wall: Wall, fixture: Fixture) -> list[Point2D]:
    return _local_rect_to_world(wall, fixture.u_offset, fixture.u_offset + fixture.width, 0.0, fixture.depth)


def _door_swing_polygon(wall: Wall, door: Door) -> list[Point2D]:
    n_sign = 1.0 if door.swing.startswith("in_") else -1.0
    reach = door.width + door.clearance
    u0 = door.u_offset
    u1 = door.u_offset + door.width
    n0 = 0.0 if n_sign > 0 else -reach
    n1 = reach if n_sign > 0 else 0.0
    return _local_rect_to_world(wall, u0, u1, n0, n1)


def _bbox(pts: list[Point2D]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _bboxes_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float], pad: float = 0.0) -> bool:
    return not (
        a[2] + pad <= b[0]
        or b[2] + pad <= a[0]
        or a[3] + pad <= b[1]
        or b[3] + pad <= a[1]
    )


def is_fixture_in_wet_zones(wall: Wall, fixture: Fixture, wet_zones: list[WetZone]) -> bool:
    if not wet_zones:
        return True
    pts = _fixture_footprint_points(wall, fixture)
    center = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    return any(_point_in_polygon(center, wz.polygon) for wz in wet_zones)


def build_pipe_stubs(fixture: Fixture) -> list[PipeStub]:
    center_u = fixture.u_offset + fixture.width / 2.0
    stubs: list[PipeStub] = []
    if fixture.type in {"sink", "bathtub", "shower"}:
        stubs.append(PipeStub(id=f"{fixture.id}_COLD", kind="cold", wall_id=fixture.wall_id, u_offset=center_u - 80.0, z_height=550.0, diameter_mm=20.0))
        stubs.append(PipeStub(id=f"{fixture.id}_HOT", kind="hot", wall_id=fixture.wall_id, u_offset=center_u + 80.0, z_height=550.0, diameter_mm=20.0))
        stubs.append(PipeStub(id=f"{fixture.id}_SEWER", kind="sewer", wall_id=fixture.wall_id, u_offset=center_u, z_height=450.0 if fixture.type == "sink" else 50.0, diameter_mm=50.0))
    elif fixture.type == "toilet":
        stubs.append(PipeStub(id=f"{fixture.id}_COLD", kind="cold", wall_id=fixture.wall_id, u_offset=center_u - 120.0, z_height=350.0, diameter_mm=20.0))
        stubs.append(PipeStub(id=f"{fixture.id}_SEWER", kind="sewer", wall_id=fixture.wall_id, u_offset=center_u, z_height=180.0, diameter_mm=110.0))
    return stubs



def _door_arc_points(wall: Wall, door: Door, steps: int = 16) -> list[Point2D]:
    _, ux, uy, nx, ny = _wall_frame(wall)
    n_sign = 1.0 if door.swing.startswith("in_") else -1.0
    hinge_left = door.swing.endswith("_left")
    hinge_u = door.u_offset if hinge_left else door.u_offset + door.width
    latch_u = door.u_offset + door.width if hinge_left else door.u_offset
    hx = wall.start[0] + ux * hinge_u
    hy = wall.start[1] + uy * hinge_u
    lx = wall.start[0] + ux * latch_u
    ly = wall.start[1] + uy * latch_u
    a0 = math.atan2(ly - hy, lx - hx)
    ox = hx + nx * (n_sign * door.width)
    oy = hy + ny * (n_sign * door.width)
    a1 = math.atan2(oy - hy, ox - hx)
    diff = (a1 - a0) % (2.0 * math.pi)
    if diff > math.pi:
        a0, a1 = a1, a0
        diff = 2.0 * math.pi - diff
    pts = [(hx, hy)]
    for i in range(steps + 1):
        ang = a0 + diff * (i / steps)
        pts.append((hx + door.width * math.cos(ang), hy + door.width * math.sin(ang)))
    return pts

def _seg_intersects_box(a: Point2D, b: Point2D, box: tuple[float, float, float, float]) -> bool:
    x0, y0, x1, y1 = box
    for i in range(8):
        t = i / 7.0
        px = a[0] + (b[0] - a[0]) * t
        py = a[1] + (b[1] - a[1]) * t
        if x0 <= px <= x1 and y0 <= py <= y1:
            return True
    return False

def _fits_at(scene: RoomScene, wall: Wall, candidate: Fixture, placed_boxes: list[tuple[float, float, float, float]], door_boxes: list[tuple[float, float, float, float]], walls_by_id: dict[str, Wall], min_gap: float) -> tuple[bool, tuple[float, float, float, float] | None]:
    if candidate.u_offset < 0.0 or candidate.u_offset + candidate.width > wall.length + 1e-6:
        return False, None
    if not is_fixture_in_wet_zones(wall, candidate, scene.wet_zones):
        return False, None
    box = _bbox(_fixture_footprint_points(wall, candidate))
    if any(_bboxes_overlap(box, d_box, pad=0.0) for d_box in door_boxes):
        return False, None
    for d in scene.doors:
        dw = walls_by_id.get(d.wall_id)
        if not dw:
            continue
        arc_pts = _door_arc_points(dw, d)
        hinge = arc_pts[0]
        leaf_tip = arc_pts[-1]
        rect_poly = [(box[0], box[1]), (box[2], box[1]), (box[2], box[3]), (box[0], box[3])]
        if _seg_intersects_box(hinge, leaf_tip, box) or any(_point_in_polygon(pt, rect_poly) for pt in arc_pts):
            return False, None
    if any(_bboxes_overlap(box, p_box, pad=min_gap) for p_box in placed_boxes):
        return False, None
    return True, box

def _validate_and_place(scene: RoomScene, fixtures: list[Fixture], min_gap: float = 50.0, step: float = 50.0) -> list[Fixture]:
    walls_by_id = {w.id: w for w in scene.walls}
    door_boxes = [_bbox(_door_swing_polygon(walls_by_id[d.wall_id], d)) for d in scene.doors if d.wall_id in walls_by_id]
    placed_boxes: list[tuple[float, float, float, float]] = []
    accepted: list[Fixture] = []
    for fx in fixtures:
        wall = walls_by_id.get(fx.wall_id)
        if not wall:
            continue
        offsets = [fx.u_offset]
        max_delta = wall.length
        d = step
        while d <= max_delta:
            if fx.u_offset + d <= wall.length:
                offsets.append(fx.u_offset + d)
            if fx.u_offset - d >= 0.0:
                offsets.append(fx.u_offset - d)
            d += step
        placed_fx = None
        placed_box = None
        for u_try in offsets:
            cand = fx.model_copy(update={"u_offset": u_try})
            ok, box = _fits_at(scene, wall, cand, placed_boxes, door_boxes, walls_by_id, min_gap)
            if ok and box is not None:
                stubs = fx.pipe_stubs or build_pipe_stubs(cand)
                placed_fx = cand.model_copy(update={"pipe_stubs": stubs})
                placed_box = box
                break
        if placed_fx is not None and placed_box is not None:
            placed_boxes.append(placed_box)
            accepted.append(placed_fx)
    return accepted

def generate_variants(scene: RoomScene) -> list[LayoutVariant]:
    primary_wall = scene.walls[0]
    secondary_wall = scene.walls[1] if len(scene.walls) > 1 else primary_wall

    candidates = [
        LayoutVariant(
            variant_id="V1",
            title="Ванна вдоль основной стены + раковина",
            fixtures=[
                Fixture(id="F_TUB", type="bathtub", wall_id=primary_wall.id, u_offset=0.0, width=1700.0, depth=750.0, height=580.0),
                Fixture(id="F_SINK", type="sink", wall_id=secondary_wall.id, u_offset=100.0, width=700.0, depth=480.0, height=850.0, mount_height=850.0),
            ],
        ),
        LayoutVariant(
            variant_id="V2",
            title="Душ + унитаз + компактная раковина",
            fixtures=[
                Fixture(id="F_SHOWER", type="shower", wall_id=primary_wall.id, u_offset=0.0, width=900.0, depth=900.0, height=2100.0),
                Fixture(id="F_WC", type="toilet", wall_id=primary_wall.id, u_offset=1050.0, width=400.0, depth=650.0, height=420.0),
                Fixture(id="F_SINK", type="sink", wall_id=secondary_wall.id, u_offset=100.0, width=600.0, depth=450.0, height=850.0, mount_height=850.0),
            ],
        ),
    ]

    return [
        LayoutVariant(
            variant_id=v.variant_id,
            title=v.title,
            fixtures=_validate_and_place(scene, v.fixtures),
        )
        for v in candidates
    ]
