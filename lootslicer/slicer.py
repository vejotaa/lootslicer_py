import json
import os
import platform
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import List, Optional, Tuple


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


def _prepare_k1c_presets(
    presets_dir: Path,
    temp_dir: Path,
    no_support: bool,
) -> Tuple[Path, Path, Path]:
    """
    Extrai os perfis da K1C de um bundle .orca_printer (ou JSONs soltos em presets/)
    e prepara machine.json, process.json (com regra de suporte) e filament.json.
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
        for fname, target in (("machine.json", "m"), ("printer.json", "m"), ("process.json", "p"), ("filament.json", "f")):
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

    if not machine_data:
        machine_data = {
            "inherits": "Creality K1C 0.4 nozzle",
            "printer_model": "Creality K1C",
            "nozzle_diameter": ["0.4"],
            "printer_extruder_id": ["1"],
            "printer_extruder_variant": ["Direct Drive Standard"],
            "printer_settings_id": "lootslicer_k1c_machine",
        }
    if not process_data:
        process_data = {
            "inherits": "0.20mm Standard @Creality K1C",
            "print_settings_id": "lootslicer_k1c_process",
        }
    if not filament_data:
        filament_data = {
            "inherits": "Creality Generic PLA @K1C",
            "filament_settings_id": ["lootslicer_k1c_filament"],
        }

    for cfg, cfg_type, cfg_name in (
        (machine_data, "machine", "lootslicer_k1c_machine"),
        (process_data, "process", "lootslicer_k1c_process"),
        (filament_data, "filament", "lootslicer_k1c_filament"),
    ):
        cfg["from"] = "User"
        cfg["type"] = cfg_type
        cfg["name"] = cfg_name
        cfg["instantiation"] = "true"
        cfg.pop("inherits", None)

    if no_support:
        process_data["enable_support"] = "0"
    else:
        process_data["enable_support"] = "1"
        process_data["support_type"] = "normal(auto)"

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
) -> List[Path]:
    """
    Fatia todas as mesas (plates) de um .3mf ou .stl forçando os presets da K1C
    e retorna a lista de arquivos .gcode gerados.
    """
    if not input_3mf.is_file():
        raise FileNotFoundError(f"Arquivo não encontrado: {input_3mf}")

    if presets_dir is None:
        presets_dir = Path(__file__).resolve().parent.parent / "presets"

    orca_bin = find_orca_slicer(orca_path)
    resources_dir = find_orca_resources(orca_bin)

    work_dir = Path(tempfile.mkdtemp(prefix="lootslicer_"))
    output_dir = work_dir / "gcode_out"
    datadir = work_dir / "orca_data"
    (datadir / "system").mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    # Vincula profiles/ como somente-leitura dentro de work_dir mantendo cwd gravável para o 00000.log
    if resources_dir and (resources_dir / "profiles").is_dir():
        try:
            (work_dir / "profiles").symlink_to(resources_dir / "profiles", target_is_directory=True)
        except OSError:
            pass

    machine_json, process_json, filament_json = _prepare_k1c_presets(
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
        str(input_3mf.resolve()),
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