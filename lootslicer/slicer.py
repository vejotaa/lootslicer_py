import json
import os
import platform
import re
import shutil
import subprocess
import uuid
import zipfile
from pathlib import Path
from typing import List, Optional, Tuple


_EXTRUDER_ATTR_RE = re.compile(r'\bextruder\s*=\s*"\d+"', re.IGNORECASE)
_MMU_ATTR_RE = re.compile(r'\s*\b(?:mmu_segmentation|paint_color)\s*=\s*"[^"]*"', re.IGNORECASE)


def find_orca_slicer(custom_path: Optional[str] = None) -> str:
    """Localiza o executável do OrcaSlicer no Arch Linux ou Windows 11."""
    if custom_path:
        p = Path(custom_path).expanduser()
        if p.is_file():
            return str(p)
        raise FileNotFoundError(f"Executável do OrcaSlicer não encontrado em: {custom_path}")

    env_path = os.environ.get("ORCA_SLICER_BIN")
    if env_path and Path(env_path).is_file():
        return env_path

    for candidate in ("orca-slicer", "OrcaSlicer"):
        found = shutil.which(candidate)
        if found:
            return found

    if platform.system() == "Windows":
        win_candidates = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "OrcaSlicer" / "orca-slicer.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "OrcaSlicer" / "orca-slicer.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "OrcaSlicer" / "orca-slicer.exe",
        ]
        for path in win_candidates:
            if path.is_file():
                return str(path)

    raise FileNotFoundError(
        "OrcaSlicer não encontrado. Instale-o ou informe o caminho via --orca-path / ORCA_SLICER_BIN."
    )


def find_orca_resources(orca_bin: str) -> Optional[Path]:
    """Localiza a pasta 'resources' da instalação do OrcaSlicer (Linux e Windows)."""
    bin_path = Path(orca_bin).resolve()
    candidates = [
        bin_path.parent / "resources",
        bin_path.parent.parent / "share" / "orca-slicer" / "resources",
        bin_path.parent.parent / "share" / "OrcaSlicer" / "resources",
        Path("/usr/share/orca-slicer/resources"),
        Path("/usr/share/OrcaSlicer/resources"),
        Path("/opt/orca-slicer/resources"),
    ]
    for candidate in candidates:
        if (candidate / "profiles").is_dir():
            return candidate
    return None


def _normalize_3mf_single_filament(input_file: Path, temp_dir: Path) -> Tuple[Path, dict]:
    """
    Converte projetos .3mf multi-cor (AMS/MMU) para 1 único filamento/extrusora dentro de temp_dir
    e retorna (caminho_do_3mf_normalizado, base_project_settings).
    """
    if not zipfile.is_zipfile(input_file):
        return input_file, {}

    normalized_3mf = temp_dir / "normalized_single.3mf"
    base_settings: dict = {}

    single_item_list_keys = {
        "filament_colour",
        "filament_type",
        "filament_diameter",
        "filament_density",
        "filament_flow_ratio",
        "filament_cost",
        "filament_ids",
        "filament_settings_id",
        "filament_vendor",
        "filament_soluble",
        "filament_is_support",
        "filament_max_volumetric_speed",
        "nozzle_temperature",
        "nozzle_temperature_initial_layer",
        "hot_plate_temp",
        "hot_plate_temp_initial_layer",
        "cool_plate_temp",
        "cool_plate_temp_initial_layer",
        "eng_plate_temp",
        "eng_plate_temp_initial_layer",
        "textured_plate_temp",
        "textured_plate_temp_initial_layer",
    }

    with zipfile.ZipFile(input_file, "r") as zin, zipfile.ZipFile(
        normalized_3mf, "w", compression=zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            raw_bytes = zin.read(item.filename)

            if item.filename == "Metadata/model_settings.config":
                xml_text = raw_bytes.decode("utf-8", errors="replace")
                xml_text = _EXTRUDER_ATTR_RE.sub('extruder="1"', xml_text)
                xml_text = _MMU_ATTR_RE.sub("", xml_text)
                raw_bytes = xml_text.encode("utf-8")

            elif item.filename == "Metadata/project_settings.config":
                loaded = json.loads(raw_bytes.decode("utf-8", errors="replace"))
                if isinstance(loaded, dict):
                    for key in single_item_list_keys:
                        val = loaded.get(key)
                        if isinstance(val, list) and len(val) > 1:
                            loaded[key] = [val[0]]
                    loaded["enable_prime_tower"] = "0"
                    loaded["single_extruder_multi_material"] = "0"
                    loaded["flush_volumes_matrix"] = ["0"]
                    base_settings = loaded
                    raw_bytes = json.dumps(loaded, indent=2).encode("utf-8")

            zout.writestr(item, raw_bytes)

    return normalized_3mf, base_settings


def _prepare_k1c_presets(
    base_settings: dict,
    presets_dir: Path,
    temp_dir: Path,
    no_support: bool,
) -> Tuple[Path, Path, Path]:
    """
    Combina a base limpa do .3mf com os perfis oficiais da K1C em presets/,
    garantindo 1 único filamento PLA 1.75mm, larguras de linha 0.4mm e velocidades reais da K1C.
    """
    machine_data: dict = {}
    process_data: dict = {}
    filament_data: dict = {}

    bundles = sorted(presets_dir.glob("*.orca_printer")) if presets_dir.is_dir() else []
    if bundles:
        with zipfile.ZipFile(bundles[0], "r") as zf:
            for member in zf.namelist():
                lower_name = member.lower()
                if not lower_name.endswith(".json") or lower_name.endswith("bundle_structure.json"):
                    continue
                content = json.loads(zf.read(member).decode("utf-8", errors="replace"))
                if not isinstance(content, dict):
                    continue

                parts = [p.lower() for p in Path(member).parts]
                p_type = str(content.get("type", "")).lower()

                if p_type in ("machine", "printer") or "printer" in parts or "machine" in parts:
                    machine_data = content
                elif p_type == "process" or "process" in parts:
                    process_data = content
                elif p_type == "filament" or "filament" in parts:
                    filament_data = content
    else:
        for fname, target in (
            ("machine.json", "m"),
            ("printer.json", "m"),
            ("process.json", "p"),
            ("filament.json", "f"),
        ):
            fpath = presets_dir / fname
            if fpath.is_file():
                loaded = json.loads(fpath.read_text(encoding="utf-8"))
                if target == "m":
                    machine_data = loaded
                elif target == "p":
                    process_data = loaded
                elif target == "f":
                    filament_data = loaded

    if not (machine_data or process_data or filament_data):
        raise FileNotFoundError(
            f"Nenhum preset JSON válido encontrado em '{presets_dir}'. "
            "Exporte um pacote .orca_printer do OrcaSlicer para a pasta presets/."
        )

    def _sanitize_dict(d: dict) -> dict:
        return {
            k: v
            for k, v in d.items()
            if v is not None and not (isinstance(v, list) and len(v) == 0)
        }

    # 1. Máquina K1C (extrusora única)
    final_machine = (
        dict(machine_data)
        if machine_data
        else {
            "printer_model": "Creality K1C",
            "nozzle_diameter": ["0.4"],
            "printer_extruder_id": ["1"],
            "printer_extruder_variant": ["Direct Drive Standard"],
        }
    )
    final_machine["single_extruder_multi_material"] = "0"

    # 2. Processo K1C (0.20mm Standard sem ironing nem torre de purga)
    k1c_process_defaults = {
        "layer_height": "0.2",
        "initial_layer_print_height": "0.2",
        "line_width": "0.42",
        "initial_layer_line_width": "0.5",
        "outer_wall_line_width": "0.42",
        "inner_wall_line_width": "0.45",
        "sparse_infill_line_width": "0.45",
        "internal_solid_infill_line_width": "0.42",
        "top_surface_line_width": "0.42",
        "support_line_width": "0.42",
        "wall_loops": "2",
        "top_shell_layers": "4",
        "bottom_shell_layers": "3",
        "sparse_infill_density": "15%",
        "sparse_infill_pattern": "grid",
        "outer_wall_speed": "200",
        "inner_wall_speed": "300",
        "sparse_infill_speed": "270",
        "internal_solid_infill_speed": "250",
        "top_surface_speed": "200",
        "travel_speed": "500",
        "initial_layer_speed": "50",
        "initial_layer_infill_speed": "105",
        "default_acceleration": "12000",
        "outer_wall_acceleration": "5000",
        "inner_wall_acceleration": "5000",
        "travel_acceleration": "12000",
        "ironing_type": "no ironing",
        "enable_prime_tower": "0",
    }
    final_process = {**base_settings, **k1c_process_defaults, **process_data}
    if final_process.get("layer_height") == "0.08" and len(process_data) <= 10:
        final_process["layer_height"] = "0.2"

    # 3. Filamento único PLA 1.75mm K1C
    k1c_filament_defaults = {
        "filament_type": ["PLA"],
        "filament_diameter": ["1.75"],
        "filament_density": ["1.24"],
        "filament_flow_ratio": ["0.98"],
        "filament_cost": ["125"],
        "nozzle_temperature": ["220"],
        "nozzle_temperature_initial_layer": ["220"],
        "hot_plate_temp": ["55"],
        "hot_plate_temp_initial_layer": ["55"],
        "filament_max_volumetric_speed": ["23"],
    }
    final_filament = {**k1c_filament_defaults, **filament_data}

    final_machine = _sanitize_dict(final_machine)
    final_process = _sanitize_dict(final_process)
    final_filament = _sanitize_dict(final_filament)

    for cfg, cfg_type, cfg_name in (
        (final_machine, "machine", "lootslicer_k1c_machine"),
        (final_process, "process", "lootslicer_k1c_process"),
        (final_filament, "filament", "lootslicer_k1c_filament"),
    ):
        cfg["from"] = "User"
        cfg["type"] = cfg_type
        cfg["name"] = cfg_name
        cfg["instantiation"] = "true"
        cfg.pop("inherits", None)

    if no_support:
        final_process["enable_support"] = "0"
    else:
        final_process["enable_support"] = "1"
        final_process["support_type"] = "normal(auto)"

    machine_out = temp_dir / "k1c_machine.json"
    process_out = temp_dir / "k1c_process.json"
    filament_out = temp_dir / "k1c_filament.json"

    machine_out.write_text(json.dumps(final_machine, indent=2), encoding="utf-8")
    process_out.write_text(json.dumps(final_process, indent=2), encoding="utf-8")
    filament_out.write_text(json.dumps(final_filament, indent=2), encoding="utf-8")

    return machine_out, process_out, filament_out


def slice_3mf(
    input_3mf: Path,
    no_support: bool = False,
    orca_path: Optional[str] = None,
    presets_dir: Optional[Path] = None,
    temp_root: Optional[Path] = None,
) -> List[Path]:
    """
    Fatia todas as mesas (plates) de um .3mf ou .stl em modo de filamento único forçando
    os presets da K1C dentro de ./tmp/ no próprio repositório e retorna os .gcode gerados.
    """
    if not input_3mf.is_file():
        raise FileNotFoundError(f"Arquivo não encontrado: {input_3mf}")

    repo_root = Path(__file__).resolve().parent.parent
    if presets_dir is None:
        presets_dir = repo_root / "presets"
    if temp_root is None:
        temp_root = repo_root / "tmp"

    orca_bin = find_orca_slicer(orca_path)
    resources_dir = find_orca_resources(orca_bin)

    work_dir = temp_root / f"run_{uuid.uuid4().hex[:8]}"
    output_dir = work_dir / "gcode_out"
    datadir = work_dir / "orca_data"
    (datadir / "system").mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    if resources_dir and (resources_dir / "profiles").is_dir():
        try:
            (work_dir / "profiles").symlink_to(resources_dir / "profiles", target_is_directory=True)
        except OSError:
            pass

    target_model, base_settings = _normalize_3mf_single_filament(
        input_file=input_3mf.resolve(),
        temp_dir=work_dir,
    )

    machine_json, process_json, filament_json = _prepare_k1c_presets(
        base_settings=base_settings,
        presets_dir=presets_dir,
        temp_dir=work_dir,
        no_support=no_support,
    )

    cmd = [
        orca_bin,
        "--datadir",
        str(datadir),
        "--slice",
        "0",
        "--outputdir",
        str(output_dir),
        "--load-settings",
        f"{machine_json};{process_json}",
        "--load-filaments",
        str(filament_json),
        str(target_model),
    ]

    result = subprocess.run(
        cmd,
        cwd=str(work_dir),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    gcode_files = list(output_dir.glob("*.gcode"))
    if result.returncode != 0 or not gcode_files:
        shutil.rmtree(work_dir, ignore_errors=True)
        raise RuntimeError(
            f"Falha ao fatiar '{input_3mf.name}' (exit={result.returncode}).\n"
            f"STDERR: {result.stderr.strip()}\nSTDOUT: {result.stdout.strip()}"
        )

    return gcode_files