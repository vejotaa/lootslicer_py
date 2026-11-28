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
                if not member.endswith(".json"):
                    continue
                content = json.loads(zf.read(member).decode("utf-8", errors="replace"))
                p_type = content.get("type", "").lower()
                if p_type == "machine" or "/machine/" in member:
                    machine_data = content
                elif p_type == "process" or "/process/" in member:
                    process_data = content
                elif p_type == "filament" or "/filament/" in member:
                    filament_data = content
    else:
        # Fallback: lê machine.json, process.json e filament.json diretamente da pasta presets/
        m_file = presets_dir / "machine.json"
        p_file = presets_dir / "process.json"
        f_file = presets_dir / "filament.json"
        if m_file.is_file() and p_file.is_file() and f_file.is_file():
            machine_data = json.loads(m_file.read_text(encoding="utf-8"))
            process_data = json.loads(p_file.read_text(encoding="utf-8"))
            filament_data = json.loads(f_file.read_text(encoding="utf-8"))

    if not (machine_data and process_data and filament_data):
        raise FileNotFoundError(
            f"Presets da K1C não encontrados em '{presets_dir}'. "
            "Exporte um pacote .orca_printer do OrcaSlicer para a pasta presets/."
        )

    # Normaliza metadados para o OrcaSlicer CLI aceitar em qualquer SO
    for cfg, cfg_type, cfg_name in (
        (machine_data, "machine", "lootslicer_k1c_machine"),
        (process_data, "process", "lootslicer_k1c_process"),
        (filament_data, "filament", "lootslicer_k1c_filament"),
    ):
        cfg["from"] = "User"
        cfg["type"] = cfg_type
        cfg["name"] = cfg_name

    # Aplica suporte normal(auto) por padrão ou desativa com -ns / --no-support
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

    work_dir = Path(tempfile.mkdtemp(prefix="lootslicer_"))
    output_dir = work_dir / "gcode_out"
    output_dir.mkdir(parents=True, exist_ok=True)

    machine_json, process_json, filament_json = _prepare_k1c_presets(
        presets_dir=presets_dir,
        temp_dir=work_dir,
        no_support=no_support,
    )

    cmd = [
        orca_bin,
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