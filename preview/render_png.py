from pathlib import Path
import ezdxf
from ezdxf.addons.drawing import Frontend, RenderContext, matplotlib as dxf_mpl
import matplotlib.pyplot as plt


def render_dxf_to_png(dxf_path: str | Path, png_path: str | Path, dpi: int = 180) -> Path:
    src = Path(dxf_path)
    dst = Path(png_path)
    dst.parent.mkdir(parents=True, exist_ok=True)

    doc = ezdxf.readfile(src)
    msp = doc.modelspace()

    fig = plt.figure(figsize=(12, 6))
    ax = fig.add_axes([0.02, 0.02, 0.96, 0.96])
    ctx = RenderContext(doc)
    out = dxf_mpl.MatplotlibBackend(ax)
    Frontend(ctx, out).draw_layout(msp, finalize=True)

    ax.set_aspect("equal")
    ax.axis("off")
    fig.savefig(dst, dpi=dpi)
    plt.close(fig)
    return dst
