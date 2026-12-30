from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class WallBounds:
    wall_id: str
    u_min: float
    u_max: float
    clearance_mm: float = 50.0


@dataclass(frozen=True)
class FixtureSpec:
    fixture_id: str
    width_mm: float
    preferred_u: float
    priority: int = 1


@dataclass(frozen=True)
class DoorSwingZone:
    door_id: str
    u_start: float
    u_end: float
    buffer_mm: float = 150.0


@dataclass
class PlacementResult:
    variant: str
    placed: dict[str, float]
    dropped: list[str]
    shifts: list[dict[str, float | str]]
    collisions: list[tuple[str, str]]

    @property
    def max_shift_mm(self) -> float:
        if not self.shifts:
            return 0.0
        return max(abs(float(s["delta"])) for s in self.shifts)

    def score_key(self) -> tuple[int, int, float]:
        return (len(self.dropped), len(self.collisions), self.max_shift_mm)


@dataclass
class SolverConfig:
    max_shift_mm: float = 900.0
    step_mm: float = 50.0
    door_zones: list[DoorSwingZone] = field(default_factory=list)


def _overlaps_1d(a0: float, a1: float, b0: float, b1: float) -> bool:
    return min(a1, b1) - max(a0, b0) > 1e-6


def solve_wall_layout(
    variant: str,
    wall: WallBounds,
    fixtures: list[FixtureSpec],
    config: SolverConfig | None = None,
) -> PlacementResult:
    cfg = config or SolverConfig()
    ordered = sorted(fixtures, key=lambda f: (-f.priority, f.fixture_id))
    placed: dict[str, float] = {}
    placed_intervals: list[tuple[str, float, float]] = []
    dropped: list[str] = []
    shifts: list[dict[str, float | str]] = []
    collisions: list[tuple[str, str]] = []

    usable_min = wall.u_min + wall.clearance_mm
    usable_max = wall.u_max - wall.clearance_mm

    for fx in ordered:
        span = fx.width_mm
        if usable_max - usable_min < span:
            dropped.append(fx.fixture_id)
            continue

        clamped_pref = max(usable_min, min(usable_max - span, fx.preferred_u))
        candidates = [clamped_pref]
        offset = cfg.step_mm
        while offset <= cfg.max_shift_mm:
            for sign in (-1.0, 1.0):
                u = clamped_pref + sign * offset
                if usable_min <= u <= usable_max - span:
                    candidates.append(u)
            offset += cfg.step_mm

        chosen_u: float | None = None
        for cand in candidates:
            if abs(cand - fx.preferred_u) > cfg.max_shift_mm:
                continue
            cand_end = cand + span
            blocked = False
            for dz in cfg.door_zones:
                if _overlaps_1d(cand, cand_end, dz.u_start - dz.buffer_mm, dz.u_end + dz.buffer_mm):
                    blocked = True
                    break
            if blocked:
                continue
            for _, p0, p1 in placed_intervals:
                if _overlaps_1d(cand, cand_end, p0, p1):
                    blocked = True
                    break
            if not blocked:
                chosen_u = cand
                break

        if chosen_u is None:
            dropped.append(fx.fixture_id)
            continue

        placed[fx.fixture_id] = chosen_u
        placed_intervals.append((fx.fixture_id, chosen_u, chosen_u + span))
        delta = chosen_u - fx.preferred_u
        if abs(delta) > 1e-6:
            shifts.append(
                {
                    "fixture_id": fx.fixture_id,
                    "from_u": fx.preferred_u,
                    "to_u": chosen_u,
                    "delta": delta,
                }
            )

    for i, (id_a, a0, a1) in enumerate(placed_intervals):
        for id_b, b0, b1 in placed_intervals[i + 1 :]:
            if _overlaps_1d(a0, a1, b0, b1):
                collisions.append((id_a, id_b))

    return PlacementResult(
        variant=variant,
        placed=placed,
        dropped=sorted(dropped),
        shifts=shifts,
        collisions=collisions,
    )


def select_best_variant(results: list[PlacementResult]) -> PlacementResult:
    if not results:
        raise ValueError("results must not be empty")
    return min(results, key=lambda r: r.score_key())


def build_variants_from_layout(
    wall: WallBounds,
    fixtures: list[FixtureSpec],
    door_zones_v1: list[DoorSwingZone],
    door_zones_v2: list[DoorSwingZone] | None = None,
    max_shift_v1: float = 500.0,
    max_shift_v2: float = 900.0,
    step_mm: float = 50.0,
) -> tuple[dict[str, PlacementResult], PlacementResult]:
    v1 = solve_wall_layout(
        "V1",
        wall,
        fixtures,
        SolverConfig(max_shift_mm=max_shift_v1, step_mm=step_mm, door_zones=door_zones_v1),
    )
    v2 = solve_wall_layout(
        "V2",
        wall,
        fixtures,
        SolverConfig(
            max_shift_mm=max_shift_v2,
            step_mm=step_mm,
            door_zones=door_zones_v2 if door_zones_v2 is not None else door_zones_v1,
        ),
    )
    variants = {"V1": v1, "V2": v2}
    best = select_best_variant([v1, v2])
    return variants, best
