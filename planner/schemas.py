from typing import Literal
from pydantic import BaseModel, Field

Point2D = tuple[float, float]

class Wall(BaseModel):
    id: str
    start: Point2D
    end: Point2D
    thickness: float = 120.0
    height: float = 2700.0

    @property
    def length(self) -> float:
        dx = self.end[0] - self.start[0]
        dy = self.end[1] - self.start[1]
        return (dx * dx + dy * dy) ** 0.5

class Door(BaseModel):
    id: str
    wall_id: str
    u_offset: float
    width: float = 800.0
    swing: Literal["in_left", "in_right", "out_left", "out_right"] = "out_right"
    clearance: float = 100.0

class WetZone(BaseModel):
    id: str
    polygon: list[Point2D] = Field(min_length=3)

class PipeStub(BaseModel):
    id: str
    kind: Literal["cold", "hot", "sewer"]
    wall_id: str
    u_offset: float
    z_height: float
    diameter_mm: float = 50.0

class Fixture(BaseModel):
    id: str
    type: str
    wall_id: str
    u_offset: float
    width: float
    depth: float
    height: float
    mount_height: float = 0.0
    pipe_stubs: list[PipeStub] = Field(default_factory=list)

class LayoutVariant(BaseModel):
    variant_id: str
    title: str
    fixtures: list[Fixture] = Field(default_factory=list)

class RoomScene(BaseModel):
    room_id: str
    units: str = "mm"
    walls: list[Wall]
    doors: list[Door] = Field(default_factory=list)
    wet_zones: list[WetZone] = Field(default_factory=list)
    risers: list[PipeStub] = Field(default_factory=list)
    variants: list[LayoutVariant] = Field(default_factory=list)
    approved_variant_id: str | None = None
