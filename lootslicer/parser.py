import re
from pathlib import Path
from typing import Tuple


_TIME_RE = re.compile(
    r";.*?(?:total\s+estimated\s+time|estimated\s+printing\s+time(?:\s*\([^)]+\))?)\s*[:=]\s*([^;\r\n]+)",
    re.IGNORECASE,
)
_TOTAL_FILAMENT_G_RE = re.compile(
    r";\s*total\s+filament\s+used\s*\[g\]\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)",
    re.IGNORECASE,
)
_FILAMENT_LIST_G_RE = re.compile(
    r";\s*filament\s+used\s*\[g\]\s*[:=]\s*([0-9.,\s]+)",
    re.IGNORECASE,
)
_PLATE_NUM_RE = re.compile(r"plate[_-]?(\d+)", re.IGNORECASE)


def _parse_duration_to_hours(raw_time: str) -> float:
    """Converte strings como '1d 2h 30m 15s' ou '23m 45s' para horas decimais."""
    days = hours = minutes = seconds = 0.0

    d_match = re.search(r"(\d+(?:\.\d+)?)\s*d", raw_time)
    h_match = re.search(r"(\d+(?:\.\d+)?)\s*h", raw_time)
    m_match = re.search(r"(\d+(?:\.\d+)?)\s*m(?!s)", raw_time)
    s_match = re.search(r"(\d+(?:\.\d+)?)\s*s", raw_time)

    if d_match:
        days = float(d_match.group(1))
    if h_match:
        hours = float(h_match.group(1))
    if m_match:
        minutes = float(m_match.group(1))
    if s_match:
        seconds = float(s_match.group(1))

    return (days * 24.0) + hours + (minutes / 60.0) + (seconds / 3600.0)


def extract_plate_number(gcode_path: Path, fallback_index: int) -> int:
    match = _PLATE_NUM_RE.search(gcode_path.stem)
    return int(match.group(1)) if match else fallback_index


def parse_gcode_metrics(gcode_path: Path) -> Tuple[float, float]:
    """Retorna (tempo_em_horas_decimais, filamento_em_gramas) de um arquivo G-code."""
    printing_time_hours = None
    total_filament_grams = None
    per_extruder_grams = None

    with gcode_path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.startswith(";"):
                continue

            stripped = line.strip()

            if printing_time_hours is None:
                t_match = _TIME_RE.search(stripped)
                if t_match:
                    printing_time_hours = _parse_duration_to_hours(t_match.group(1))

            if total_filament_grams is None:
                tot_match = _TOTAL_FILAMENT_G_RE.search(stripped)
                if tot_match:
                    total_filament_grams = float(tot_match.group(1))

            if per_extruder_grams is None:
                list_match = _FILAMENT_LIST_G_RE.search(stripped)
                if list_match:
                    values = [
                        float(v.strip())
                        for v in list_match.group(1).split(",")
                        if v.strip()
                    ]
                    if values:
                        per_extruder_grams = sum(values)

            if printing_time_hours is not None and total_filament_grams is not None:
                break

    material_grams = total_filament_grams if total_filament_grams is not None else per_extruder_grams

    if printing_time_hours is None or material_grams is None:
        raise ValueError(
            f"Não foi possível extrair tempo ou filamento de '{gcode_path.name}'. "
            f"(tempo={printing_time_hours}, filamento={material_grams})"
        )

    return printing_time_hours, material_grams