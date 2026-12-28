from pathlib import Path
import ezdxf
from pypdf import PdfWriter

from cad.elevation_exporter import export_elevations_dxf
from cad.plan_exporter import export_variants_dxf
from ingest.dxf_loader import load_room_from_dxf
from ingest.pdf_loader import load_room_from_pdf
from planner.schemas import Door
from planner.solver import generate_variants
from preview.render_png import render_dxf_to_png

tmp = Path("out/smoke")
tmp.mkdir(parents=True, exist_ok=True)

# 1. Генерируем синтетический входной DXF (стены 2600x2200 + мокрая зона)
in_dxf = tmp / "room_in.dxf"
doc = ezdxf.new("R2018")
msp = doc.modelspace()
msp.add_lwpolyline([(0, 0), (2600, 0), (2600, 2200), (0, 2200)], close=True, dxfattribs={"layer": "WALLS"})
msp.add_lwpolyline([(0, 0), (2600, 0), (2600, 2200), (0, 2200)], close=True, dxfattribs={"layer": "WET_ZONE"})
doc.saveas(in_dxf)

# 2. Генерируем синтетический входной PDF
in_pdf = tmp / "room_in.pdf"
writer = PdfWriter()
writer.add_blank_page(width=2600, height=2200)
with in_pdf.open("wb") as f:
    writer.write(f)

for label, scene in [("dxf", load_room_from_dxf(in_dxf)), ("pdf", load_room_from_pdf(in_pdf))]:
    scene.doors = [Door(id="D1", wall_id=scene.walls[0].id, u_offset=1800.0, width=700.0, swing="out_right")]
    scene.variants = generate_variants(scene)
    scene.approved_variant_id = scene.variants[0].variant_id
    plan_path = tmp / f"{label}_variants.dxf"
    png_path = tmp / f"{label}_variants.png"
    elev_path = tmp / f"{label}_elevations.dxf"
    export_variants_dxf(scene, str(plan_path))
    render_dxf_to_png(plan_path, png_path)
    export_elevations_dxf(scene, str(elev_path))
    print(f"OK [{label}]: walls={len(scene.walls)} variants={len(scene.variants)} plan={plan_path.stat().st_size}B png={png_path.stat().st_size}B elev={elev_path.stat().st_size}B")
