from pathlib import Path
from pypdf import PdfReader

from planner.schemas import Point2D, RoomScene, Wall, WetZone


def _box_to_walls(width: float, height: float, wall_height: float) -> list[Wall]:
    pts: list[Point2D] = [
        (0.0, 0.0),
        (width, 0.0),
        (width, height),
        (0.0, height),
    ]
    return [
        Wall(id=f"W{i + 1}", start=pts[i], end=pts[(i + 1) % 4], height=wall_height)
        for i in range(4)
    ]


def load_room_from_pdf(
    pdf_path: str | Path,
    page_index: int = 0,
    room_id: str | None = None,
    scale_mm_per_pt: float = 1.0,
    default_height: float = 2700.0,
) -> RoomScene:
    path = Path(pdf_path)
    reader = PdfReader(str(path))
    page = reader.pages[page_index]

    box = page.mediabox
    width = float(box.width) * scale_mm_per_pt
    height = float(box.height) * scale_mm_per_pt

    walls = _box_to_walls(width, height, default_height)
    wet_zones: list[WetZone] = []

    return RoomScene(
        room_id=room_id or path.stem,
        walls=walls,
        wet_zones=wet_zones,
    )
