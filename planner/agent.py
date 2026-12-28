import json
import os
import urllib.request

from planner.schemas import LayoutVariant, RoomScene
from planner.solver import generate_variants, is_fixture_in_wet_zones


def propose_variants_with_llm(
    scene: RoomScene,
    model: str = "gpt-4o-mini",
    api_key: str | None = None,
    base_url: str = "https://api.openai.com/v1/chat/completions",
    timeout: float = 25.0,
) -> list[LayoutVariant]:
    key = api_key or os.getenv("OPENAI_API_KEY")
    if not key:
        return generate_variants(scene)

    walls_by_id = {w.id: w for w in scene.walls}
    prompt_payload = {
        "room_id": scene.room_id,
        "units": scene.units,
        "walls": [
            {"id": w.id, "start": w.start, "end": w.end, "length": round(w.length, 1), "height": w.height}
            for w in scene.walls
        ],
        "wet_zones": [{"id": wz.id, "polygon": wz.polygon} for wz in scene.wet_zones],
        "requested_variants": 3,
    }

    system_msg = (
        "Ты архитектор-планировщик. Верни ТОЛЬКО валидный JSON-объект вида "
        '{"variants":[{"variant_id":"V1","title":"...","fixtures":[{"id":"F1","type":"bathtub|toilet|sink|shower",'
        '"wall_id":"W1","u_offset":0,"width":1700,"depth":750,"height":580,"mount_height":0}]}]}. '
        "Размещай сантехнику строго в пределах длин стен и мокрых зон (в мм)."
    )

    body = json.dumps(
        {
            "model": model,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": json.dumps(prompt_payload, ensure_ascii=False)},
            ],
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        base_url,
        data=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        content = data["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        raw_variants = parsed.get("variants", [])
    except Exception:
        return generate_variants(scene)

    validated: list[LayoutVariant] = []
    for idx, item in enumerate(raw_variants, start=1):
        try:
            variant = LayoutVariant.model_validate(
                {
                    "variant_id": item.get("variant_id") or f"V{idx}",
                    "title": item.get("title") or f"Вариант {idx}",
                    "fixtures": item.get("fixtures", []),
                }
            )
        except Exception:
            continue

        kept = []
        for fx in variant.fixtures:
            wall = walls_by_id.get(fx.wall_id)
            if not wall:
                continue
            if fx.u_offset < 0 or fx.u_offset + fx.width > wall.length + 1e-6:
                continue
            if not is_fixture_in_wet_zones(wall, fx, scene.wet_zones):
                continue
            kept.append(fx)
        if kept:
            validated.append(LayoutVariant(variant_id=variant.variant_id, title=variant.title, fixtures=kept))

    return validated or generate_variants(scene)
