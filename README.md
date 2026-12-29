[![verify](https://github.com/sergeygolofast-ui/cad_agent/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/sergeygolofast-ui/cad_agent/actions/workflows/verify.yml)

## Опциональная дверь на плане

<!-- door-cli-example -->
```bash
.venv/bin/python pipeline.py --door-wall W1 --door-u 1800 --door-width 700 --door-swing out_right
```
<!-- door-cli-example -->

## Слои DXF

<!-- dxf-layers-table -->
| Слой | Файл | Назначение |
|---|---|---|
| `A-WALL` | `variants.dxf` | Стены плана |
| `A-DOOR` | `variants.dxf` | Проём / порог двери |
| `A-DOOR-SWING` | `variants.dxf` | Полотно и дуга открывания двери |
| `A-PLMB` | `variants.dxf` | Сантехника и оборудование |
| `A-WETZONE` | `variants.dxf` | Контуры мокрых зон |
| `A-TEXT` | `variants.dxf` | Подписи вариантов и приборов |
| `EL-AXIS` | `elevations_V1.dxf` | Оси развёрток |
| `EL-DIM` | `elevations_V1.dxf` | Размерные линии |
| `EL-PIPE-COLD` | `elevations_V1.dxf` | Трубы холодного водоснабжения |
| `EL-PIPE-HOT` | `elevations_V1.dxf` | Трубы горячего водоснабжения |
| `EL-PIPE-SEWER` | `elevations_V1.dxf` | Канализация |
<!-- dxf-layers-table -->
