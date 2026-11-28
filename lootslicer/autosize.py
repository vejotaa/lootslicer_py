import json
import math
import re
import subprocess
from pathlib import Path
from typing import Sequence


MAX_AUTOSIZE_PLATES = 36
_DIMENSION_TOLERANCE_MM = 0.001
_MANUAL_HINT = "Ajuste o modelo manualmente e fatie-o novamente."


def _run_orca(orca_bin: str, work_dir: Path, args: Sequence[str], context: str) -> str:
    result = subprocess.run(
        [orca_bin, *args],
        cwd=work_dir,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"{context} (OrcaSlicer exit={result.returncode}). {detail}")
    return result.stdout


def _inspect_mesh(orca_bin: str, work_dir: Path, path: Path) -> dict:
    result = _run_orca(
        orca_bin, work_dir, ["--allow-newer-file", "--inspect-mesh", str(path)],
        f"Falha ao medir '{path.name}'",
    )
    try:
        objects = json.loads(result)["objects"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"O OrcaSlicer retornou uma medição inválida para '{path.name}'.") from exc
    if len(objects) != 1 or objects[0]["instance_count"] != 1:
        raise ValueError("--autosize requer um arquivo com um único modelo e uma única instância.")
    return objects[0]


def build_autosize_project(
    orca_bin: str, source: Path, work_dir: Path, settings: dict, heights_cm: Sequence[float]
) -> Path:
    """Verifica as dimensões e prepara uma mesa por altura antes de fatiar."""
    if not 1 <= len(heights_cm) <= MAX_AUTOSIZE_PLATES:
        raise ValueError(f"--autosize aceita de 1 a {MAX_AUTOSIZE_PLATES} alturas.")
    if any(not math.isfinite(height * 10) or height <= 0 for height in heights_cm):
        raise ValueError("--autosize aceita somente alturas positivas e finitas em centímetros.")

    dimensions = _inspect_mesh(orca_bin, work_dir, source)["bbox_world"]["size"]
    if any(not math.isfinite(size) or size <= 0 for size in dimensions):
        raise ValueError("O modelo precisa ter largura, profundidade e altura positivas.")

    x, y = zip(*(map(float, point.split("x")) for point in settings["printable_area"]))
    limits = (max(x) - min(x), max(y) - min(y), float(settings["printable_height"]))
    if any(not math.isfinite(limit) or limit <= 0 for limit in limits):
        raise ValueError("O preset precisa definir uma área e uma altura de impressão válidas.")

    labels = [f"Mesa {i} ({height:g} cm)" for i, height in enumerate(heights_cm, start=1)]
    factors = [height * 10 / dimensions[2] for height in heights_cm]
    failures = []
    for label, factor in zip(labels, factors):
        exceeded = [
            f"{axis} de {size * factor:.3f} mm excede o limite de {limit:g} mm"
            for axis, size, limit in zip(("largura", "profundidade", "altura"), dimensions, limits)
            if size * factor > limit + _DIMENSION_TOLERANCE_MM
        ]
        if exceeded:
            failures.append(f"{label}: {', '.join(exceeded)}.")
    if failures:
        raise ValueError("\n".join([*failures, _MANUAL_HINT]))

    plates = []
    for i, (label, factor) in enumerate(zip(labels, factors), start=1):
        mesh_dir = work_dir / f"size_{i}"
        mesh_dir.mkdir()
        try:
            _run_orca(
                orca_bin, work_dir,
                ["--allow-newer-file", "--arrange", "0", "--scale", str(factor),
                 "--export-stl", "--outputdir", str(mesh_dir), str(source)],
                "Falha ao aplicar a escala",
            )
            meshes = list((mesh_dir / "stl").glob("*.stl"))
            if len(meshes) != 1:
                raise RuntimeError("O OrcaSlicer não exportou uma única malha.")
            bounds = _inspect_mesh(orca_bin, work_dir, meshes[0])["bbox_object"]
            if any(
                not math.isclose(actual, size * factor, abs_tol=_DIMENSION_TOLERANCE_MM)
                for actual, size in zip(bounds["size"], dimensions)
            ):
                raise RuntimeError("As dimensões da malha exportada divergem da escala solicitada.")
        except (RuntimeError, ValueError) as exc:
            raise RuntimeError(f"{label}: {exc} {_MANUAL_HINT}") from exc

        plates.append({
            "plate_name": label,
            # O Orca posiciona cada malha dentro da sua própria mesa.
            "need_arrange": True,
            "objects": [{
                "path": str(meshes[0]), "count": 1, "filaments": [1],
                "pos_z": [-bounds["min"][2]],
            }],
        })

    assembly = work_dir / "autosize_plates.json"
    assembly.write_text(json.dumps({"plates": plates}), encoding="utf-8")
    # --load-settings aceita presets de máquina, enquanto o perfil plano é injetado no 3MF.
    machine = work_dir / "autosize_machine.json"
    machine_settings = {
        key: settings[key]
        for key in ("printable_area", "printable_height", "bed_exclude_area", "printer_model")
        if key in settings
    }
    machine_settings.update({"type": "machine", "name": "Autosize", "from": "user", "version": "2.5.1"})
    machine.write_text(json.dumps(machine_settings), encoding="utf-8")

    project = work_dir / "autosize.3mf"
    log = work_dir / "autosize_arrange.log"
    try:
        _run_orca(
            orca_bin, work_dir,
            ["--debug", "1", "--logfile", str(log),
             "--load-settings", str(machine), "--load-assemble-list", str(assembly),
             "--export-3mf", str(project)],
            "Falha ao preparar as mesas",
        )
    except RuntimeError as exc:
        details = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
        match = re.search(r"arrange failed:[^\n]*plate index (\d+)", details)
        if match and int(match[1]) < len(labels):
            raise ValueError(
                f"{labels[int(match[1])]}: o modelo não coube na área útil do preset. {_MANUAL_HINT}"
            ) from exc
        raise
    if not project.is_file():
        raise RuntimeError("O OrcaSlicer não exportou o projeto com as mesas solicitadas.")
    return project
