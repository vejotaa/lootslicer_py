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


def _populate_system_opc(presets_dir: Path, target_system_dir: Path) -> None:
    """
    Popula datadir/system com os pacotes oficiais .opc (Creality.opc, Custom.opc, OrcaFilamentLibrary.opc)
    a partir de presets/system/ no repositório ou da instalação local do OrcaSlicer (Linux/Windows).
    """
    target_system_dir.mkdir(parents=True, exist_ok=True)

    candidate_dirs = [presets_dir / "system", presets_dir]
    if platform.system() == "Windows":
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidate_dirs.append(Path(appdata) / "OrcaSlicer" / "system")
    else:
        candidate_dirs.append(Path.home() / ".config" / "OrcaSlicer" / "system")

    copied_any = False
    for src_dir in candidate_dirs:
        if not src_dir.is_dir():
            continue
        for opc_file in src_dir.glob("*.opc"):
            dest = target_system_dir / opc_file.name
            if not dest.exists():
                shutil.copy2(opc_file, dest)
                copied_any = True
        if copied_any:
            break

    if not copied_any:
        raise FileNotFoundError(
            "Nenhum arquivo .opc oficial (Creality.opc / OrcaFilamentLibrary.opc) encontrado em "
            f"'{presets_dir / 'system'}' nem na pasta de configuração do OrcaSlicer."
        )


def _normalize_3mf_single_filament(input_file: Path, temp_dir: Path) -> Path:
    """
    Converte projetos .3mf multi-cor (AMS/MMU) para 1 único filamento/extrusora dentro de temp_dir.
    """
    if not zipfile.is_zipfile(input_file):
        return input_file

    normalized_3mf = temp_dir / "normalized_single.3mf"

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
                    raw_bytes = json.dumps(loaded, indent=2).encode("utf-8")

            zout.writestr(item, raw_bytes)

    return normalized_3mf


def _prepare_k1c_presets(
    temp_dir: Path,
    no_support: bool,
) -> Tuple[Path, Path, Path]:
    """
    Gera os 3 JSONs de usuário herdando diretamente dos perfis oficiais da Creality K1C
    contidos em Creality.opc e OrcaFilamentLibrary.opc.
    """
    machine_data = {
        "from": "User",
        "type": "machine",
        "name": "lootslicer_k1c_machine",
        "inherits": "Creality K1C 0.4 nozzle",
        "instantiation": "true",
    }

    process_data = {
        "from": "User",
        "type": "process",
        "name": "lootslicer_k1c_process",
        "inherits": "0.20mm Standard @Creality K1C 0.4 nozzle",
        "instantiation": "true",
        "enable_prime_tower": "0",
        "ironing_type": "no ironing",
    }
    if no_support:
        process_data["enable_support"] = "0"
    else:
        process_data["enable_support"] = "1"
        process_data["support_type"] = "normal(auto)"

    filament_data = {
        "from": "User",
        "type": "filament",
        "name": "lootslicer_k1c_filament",
        "inherits": "Creality Generic PLA @K1-all",
        "instantiation": "true",
    }

    machine_out = temp_dir / "k1c_machine.json"
    process_out = temp_dir / "k1c_process.json"
    filament_out = temp_dir / "k1c_filament.json"

    machine_out.write_text(json.dumps(machine_data, indent=2), encoding="utf-8")
    process_out.write_text(json.dumps(process_data, indent=2), encoding="utf-8")
    filament_out.write_text(json.dumps(filament_data, indent=2), encoding="utf-8")

    return machine_out, process_out, filament_out


def slice_3mf(
    input_3mf: Path,
    no_support: bool = False,
    orca_path: Optional[str] = None,
    presets_dir: Optional[Path] = None,
    temp_root: Optional[Path] = None,
) -> List[Path]:
    """
    Fatia todas as mesas (plates) de um .3mf ou .stl em modo de filamento único usando
    a árvore oficial de perfis da Creality K1C dentro de ./tmp/ e retorna os .gcode gerados.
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
    output_dir.mkdir(parents=True, exist_ok=True)

    _populate_system_opc(presets_dir=presets_dir, target_system_dir=datadir / "system")

    if resources_dir and (resources_dir / "profiles").is_dir():
        try:
            (work_dir / "profiles").symlink_to(resources_dir / "profiles", target_is_directory=True)
        except OSError:
            pass

    target_model = _normalize_3mf_single_filament(
        input_file=input_3mf.resolve(),
        temp_dir=work_dir,
    )

    machine_json, process_json, filament_json = _prepare_k1c_presets(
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