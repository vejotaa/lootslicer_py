import json
import os
import platform
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import List, Optional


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


def _build_runtime_settings(
    input_3mf: Path,
    temp_dir: Path,
    no_support: bool,
    preset_override: Optional[Path] = None,
) -> Path:
    """
    Extrai as configurações internas do .3mf, normaliza os metadados exigidos pelo
    OrcaSlicer CLI ("from": "User", "type": "process") e aplica a regra de suporte.
    """
    settings: dict = {}

    # 1. Extrai o project_settings.config embutido no .3mf
    if zipfile.is_zipfile(input_3mf):
        with zipfile.ZipFile(input_3mf, "r") as zf:
            if "Metadata/project_settings.config" in zf.namelist():
                raw = zf.read("Metadata/project_settings.config").decode("utf-8", errors="replace")
                settings.update(json.loads(raw))

    # 2. Se existir um preset customizado na pasta presets/, mescla por cima
    if preset_override and preset_override.is_file():
        with preset_override.open("r", encoding="utf-8") as f:
            settings.update(json.load(f))

    # 3. Normaliza metadados obrigatórios para o OrcaSlicer CLI aceitar o arquivo
    settings["from"] = "User"
    settings["type"] = "process"
    settings["name"] = "lootslicer_runtime"
    settings.pop("inherits", None)

    # 4. Força suporte normal(auto) ou desativa com -ns / --no-support
    if no_support:
        settings["enable_support"] = "0"
    else:
        settings["enable_support"] = "1"
        settings["support_type"] = "normal(auto)"

    runtime_json = temp_dir / "runtime_process.json"
    with runtime_json.open("w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)

    return runtime_json


def slice_3mf(
    input_3mf: Path,
    no_support: bool = False,
    orca_path: Optional[str] = None,
    preset_override: Optional[Path] = None,
) -> List[Path]:
    """
    Fatia todas as mesas (plates) de um .3mf usando o OrcaSlicer CLI
    e retorna a lista de arquivos .gcode gerados.
    """
    if not input_3mf.is_file():
        raise FileNotFoundError(f"Arquivo .3mf não encontrado: {input_3mf}")

    orca_bin = find_orca_slicer(orca_path)

    work_dir = Path(tempfile.mkdtemp(prefix="lootslicer_"))
    output_dir = work_dir / "gcode_out"
    output_dir.mkdir(parents=True, exist_ok=True)

    runtime_settings = _build_runtime_settings(
        input_3mf=input_3mf,
        temp_dir=work_dir,
        no_support=no_support,
        preset_override=preset_override,
    )

    cmd = [
        orca_bin,
        "--slice",
        "0",
        "--outputdir",
        str(output_dir),
        "--load-settings",
        str(runtime_settings),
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