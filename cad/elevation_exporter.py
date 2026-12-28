import ezdxf

from planner.schemas import RoomScene


def export_elevations_dxf(scene: RoomScene, out_path: str, gap: float = 1200.0) -> None:
    variant_id = scene.approved_variant_id or (scene.variants[0].variant_id if scene.variants else None)
    variant = next((v for v in scene.variants if v.variant_id == variant_id), None)
    if variant is None:
        raise ValueError("Нет утверждённого или доступного варианта планировки для генерации развёрток.")

    doc = ezdxf.new("R2018")
    msp = doc.modelspace()

    for name, color in [
        ("EL-WALL", 7),
        ("EL-FIX", 5),
        ("EL-AXIS", 1),
        ("EL-DIM", 3),
        ("EL-TEXT", 2),
        ("EL-PIPE-COLD", 4),
        ("EL-PIPE-HOT", 1),
        ("EL-PIPE-SEWER", 6),
    ]:
        if name not in doc.layers:
            doc.layers.add(name, color=color)

    pipe_style = {
        "cold": ("EL-PIPE-COLD", "ХВС", 55.0),
        "hot": ("EL-PIPE-HOT", "ГВС", 55.0),
        "sewer": ("EL-PIPE-SEWER", "К", 85.0),
    }

    cursor_u = 0.0
    for wall in scene.walls:
        length = wall.length
        height = wall.height

        # Заголовок развёртки стены
        msp.add_text(
            f"ELEV {wall.id} ({variant.variant_id})",
            dxfattribs={"layer": "EL-TEXT", "height": 130},
        ).set_placement((cursor_u, height + 260))

        # Контур стены в локальных координатах (u, z)
        msp.add_lwpolyline(
            [
                (cursor_u, 0.0),
                (cursor_u + length, 0.0),
                (cursor_u + length, height),
                (cursor_u, height),
            ],
            close=True,
            dxfattribs={"layer": "EL-WALL"},
        )

        # Общий вертикальный размер по высоте стены (слева)
        dim_h = msp.add_linear_dim(
            base=(cursor_u - 420.0, 0.0),
            p1=(cursor_u, 0.0),
            p2=(cursor_u, height),
            angle=90.0,
            dxfattribs={"layer": "EL-DIM"},
        )
        dim_h.render()

        # Проекции приборов, оси привязки, вертикальные отметки и выводы труб
        for fx in variant.fixtures:
            if fx.wall_id != wall.id:
                continue
            x0 = cursor_u + fx.u_offset
            x1 = x0 + fx.width
            z0 = fx.mount_height if fx.type == "sink" else 0.0
            z1 = max(fx.height, z0 + 120.0)

            msp.add_lwpolyline(
                [(x0, z0), (x1, z0), (x1, z1), (x0, z1)],
                close=True,
                dxfattribs={"layer": "EL-FIX"},
            )

            cx = (x0 + x1) / 2.0
            axis_top = z1 + 220.0
            msp.add_line((cx, -120.0), (cx, axis_top), dxfattribs={"layer": "EL-AXIS"})
            msp.add_text(
                f"ОСЬ {fx.id}",
                dxfattribs={"layer": "EL-AXIS", "height": 65},
            ).set_placement((cx + 35.0, axis_top - 40.0))

            mount_z = fx.mount_height if fx.mount_height > 0 else z1
            msp.add_line((x0 - 80.0, mount_z), (x1 + 80.0, mount_z), dxfattribs={"layer": "EL-AXIS"})
            msp.add_text(
                f"{fx.type} (h={int(fx.height)}, z={int(mount_z)})",
                dxfattribs={"layer": "EL-TEXT", "height": 75},
            ).set_placement((x0 + 40.0, z1 + 90.0))

            dim_fx = msp.add_linear_dim(
                base=(x1 + 260.0, 0.0),
                p1=(x1, 0.0),
                p2=(x1, mount_z),
                angle=90.0,
                dxfattribs={"layer": "EL-DIM"},
            )
            dim_fx.render()

            for stub in fx.pipe_stubs:
                if stub.wall_id != wall.id:
                    continue
                layer_name, label, radius = pipe_style.get(stub.kind, ("EL-PIPE-COLD", stub.kind.upper(), 55.0))
                px = cursor_u + stub.u_offset
                pz = stub.z_height
                msp.add_circle((px, pz), radius=radius, dxfattribs={"layer": layer_name})
                msp.add_line((px - radius * 1.5, pz), (px + radius * 1.5, pz), dxfattribs={"layer": layer_name})
                msp.add_line((px, pz - radius * 1.5), (px, pz + radius * 1.5), dxfattribs={"layer": layer_name})
                msp.add_text(
                    f"{label} z={int(pz)}",
                    dxfattribs={"layer": layer_name, "height": 55},
                ).set_placement((px + radius * 1.8, pz - 25.0))

        # Размерная цепочка по длине стены
        dim = msp.add_linear_dim(
            base=(cursor_u, -350.0),
            p1=(cursor_u, 0.0),
            p2=(cursor_u + length, 0.0),
            dxfattribs={"layer": "EL-DIM"},
        )
        dim.render()

        cursor_u += length + gap

    doc.saveas(out_path)
