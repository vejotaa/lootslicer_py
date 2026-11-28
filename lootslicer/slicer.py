import json
import os
import platform
import re
import shutil
import subprocess
import uuid
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from .autosize import build_autosize_project
from .parser import extract_plate_number


_EXTRUDER_ATTR_RE = re.compile(r'\bextruder\s*=\s*"\d+"', re.IGNORECASE)
_EXTRUDER_META_RE = re.compile(
    r'(<metadata\b[^>]*\bkey\s*=\s*"extruder"[^>]*\bvalue\s*=\s*")\d+(")',
    re.IGNORECASE,
)
_EXTRUDER_META_REV_RE = re.compile(
    r'(<metadata\b[^>]*\bvalue\s*=\s*")\d+("[^>]*\bkey\s*=\s*"extruder")',
    re.IGNORECASE,
)
_MMU_ATTR_RE = re.compile(r'\s*\b(?:mmu_segmentation|paint_color)\s*=\s*"[^"]*"', re.IGNORECASE)

FILAMENT_PRESETS: Dict[str, str] = {
    "pla": "k1c_020_pla_flat.json",
    "petg": "k1c_020_petg_flat.json",
    "abs": "k1c_020_abs_flat.json",
}

FILAMENT_ALIASES: Dict[str, str] = {
    "pet": "petg",
}

SUPPORT_MODES: Dict[str, Tuple[str, Optional[str], str]] = {
    "none": ("0", None, "sem suporte"),
    "normal": ("1", "normal(auto)", "normal(auto)"),
    "tree": ("1", "tree(auto)", "tree(auto)"),
}


def normalize_filament(filament: str) -> str:
    """Normaliza o nome do filamento (aceita alias 'pet' -> 'petg')."""
    key = filament.strip().lower()
    key = FILAMENT_ALIASES.get(key, key)
    if key not in FILAMENT_PRESETS:
        valid = ", ".join(sorted(FILAMENT_PRESETS.keys()))
        raise ValueError(f"Filamento inválido: '{filament}'. Opções válidas: {valid} (alias: pet).")
    return key


def normalize_support(support: str) -> str:
    """Normaliza o modo de suporte ('none', 'normal' ou 'tree')."""
    key = support.strip().lower()
    if key not in SUPPORT_MODES:
        valid = ", ".join(SUPPORT_MODES.keys())
        raise ValueError(f"Modo de suporte inválido: '{support}'. Opções válidas: {valid}.")
    return key


def get_support_label(support: str) -> str:
    """Retorna o rótulo legível do modo de suporte para exibição."""
    return SUPPORT_MODES[normalize_support(support)][2]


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


def _build_k1c_project_settings(flat_preset_path: Path, support: str) -> dict:
    """
    Carrega o JSON plano oficial da Creality K1C (0.20mm Standard + filamento escolhido)
    e aplica as configurações de filamento único e suporte.
    """
    if not flat_preset_path.is_file():
        raise FileNotFoundError(
            f"Preset plano da K1C não encontrado em: '{flat_preset_path}'.\n"
            "Salve um projeto .3mf na GUI do OrcaSlicer com a K1C (0.20mm Standard) e o filamento desejado, depois rode:\n"
            f"  unzip -p /tmp/k1c_template.3mf Metadata/project_settings.config > {flat_preset_path}"
        )

    cfg = json.loads(flat_preset_path.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        raise ValueError(f"Formato inválido em '{flat_preset_path}': esperado objeto JSON.")

    num_filaments = len(cfg.get("filament_type", []))
    if num_filaments > 1:
        for key, val in list(cfg.items()):
            if isinstance(val, list) and len(val) == num_filaments:
                cfg[key] = [val[0]]

    cfg["enable_prime_tower"] = "0"
    cfg["single_extruder_multi_material"] = "0"
    cfg["ironing_type"] = "no ironing"

    enable_sup, sup_type, _ = SUPPORT_MODES[normalize_support(support)]
    cfg["enable_support"] = enable_sup
    if sup_type is not None:
        cfg["support_type"] = sup_type

    return cfg


def _convert_mesh_to_3mf(orca_bin: str, mesh_path: Path, work_dir: Path) -> Path:
    """Converte arquivos .stl/.obj em um .3mf temporário para permitir injeção do perfil K1C."""
    converted_3mf = work_dir / "converted_input.3mf"
    cmd = [
        orca_bin,
        "--allow-newer-file",
        "--arrange",
        "1",
        "--export-3mf",
        str(converted_3mf),
        str(mesh_path),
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
    if result.returncode != 0 or not converted_3mf.is_file():
        raise RuntimeError(
            f"Falha ao converter '{mesh_path.name}' para .3mf (exit={result.returncode}).\n"
            f"STDERR: {result.stderr.strip()}\nSTDOUT: {result.stdout.strip()}"
        )
    return converted_3mf


def _normalize_3mf_single_filament(
    input_file: Path,
    temp_dir: Path,
    k1c_settings: dict,
) -> Path:
    """
    Converte projetos .3mf multi-cor (AMS/MMU) para 1 único filamento/extrusora
    e injeta o perfil plano oficial da Creality K1C em Metadata/project_settings.config.
    """
    normalized_3mf = temp_dir / "normalized_single.3mf"
    project_settings_bytes = json.dumps(k1c_settings, indent=2).encode("utf-8")
    has_project_settings = False

    with zipfile.ZipFile(input_file, "r") as zin, zipfile.ZipFile(
        normalized_3mf, "w", compression=zipfile.ZIP_DEFLATED
    ) as zout:
        for item in zin.infolist():
            name = item.filename
            raw_bytes = zin.read(name)

            if name == "Metadata/model_settings.config":
                xml_text = raw_bytes.decode("utf-8", errors="replace")
                xml_text = _EXTRUDER_META_RE.sub(r"\g<1>1\g<2>", xml_text)
                xml_text = _EXTRUDER_META_REV_RE.sub(r"\g<1>1\g<2>", xml_text)
                xml_text = _EXTRUDER_ATTR_RE.sub('extruder="1"', xml_text)
                xml_text = _MMU_ATTR_RE.sub("", xml_text)
                raw_bytes = xml_text.encode("utf-8")

            elif name.endswith(".model") and (
                b"paint_color" in raw_bytes or b"mmu_segmentation" in raw_bytes
            ):
                xml_text = raw_bytes.decode("utf-8", errors="replace")
                xml_text = _MMU_ATTR_RE.sub("", xml_text)
                raw_bytes = xml_text.encode("utf-8")

            elif name == "Metadata/project_settings.config":
                raw_bytes = project_settings_bytes
                has_project_settings = True

            zout.writestr(name, raw_bytes)

        if not has_project_settings:
            zout.writestr("Metadata/project_settings.config", project_settings_bytes)

    return normalized_3mf


def slice_3mf(
    input_3mf: Path,
    filament: str = "pla",
    support: str = "normal",
    orca_path: Optional[str] = None,
    presets_dir: Optional[Path] = None,
    temp_root: Optional[Path] = None,
    arrange: int = 0,
    autosize: Optional[Sequence[float]] = None,
) -> List[Path]:
    """
    Fatia todas as mesas (plates) de um .3mf ou .stl em modo de filamento único usando
    o perfil plano da Creality K1C (presets/k1c_020_<filament>_flat.json) e retorna os .gcode gerados.
    """
    if not input_3mf.is_file():
        raise FileNotFoundError(f"Arquivo não encontrado: {input_3mf}")
    if autosize is not None and arrange != 0:
        raise ValueError("--autosize requer --arrange 0 para manter uma altura por mesa.")

    norm_filament = normalize_filament(filament)
    norm_support = normalize_support(support)

    repo_root = Path(__file__).resolve().parent.parent
    if presets_dir is None:
        presets_dir = repo_root / "presets"
    if temp_root is None:
        temp_root = repo_root / "tmp"

    orca_bin = os.path.abspath(find_orca_slicer(orca_path))
    flat_preset_path = presets_dir / FILAMENT_PRESETS[norm_filament]
    k1c_settings = _build_k1c_project_settings(flat_preset_path, support=norm_support)

    work_dir = temp_root.resolve() / f"run_{uuid.uuid4().hex[:8]}"
    output_dir = work_dir / "gcode_out"
    output_dir.mkdir(parents=True, exist_ok=True)

    resolved_input = input_3mf.resolve()
    if autosize is not None:
        try:
            resolved_input = build_autosize_project(
                orca_bin, resolved_input, work_dir, k1c_settings, autosize,
            )
        except (ValueError, RuntimeError, OSError):
            shutil.rmtree(work_dir, ignore_errors=True)
            raise
    elif not zipfile.is_zipfile(resolved_input):
        resolved_input = _convert_mesh_to_3mf(
            orca_bin=orca_bin,
            mesh_path=resolved_input,
            work_dir=work_dir,
        )

    target_model = _normalize_3mf_single_filament(
        input_file=resolved_input,
        temp_dir=work_dir,
        k1c_settings=k1c_settings,
    )

    cmd = [
        orca_bin,
        "--allow-newer-file",
        "--arrange",
        str(arrange),
        "--slice",
        "0",
        "--outputdir",
        str(output_dir),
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

    gcode_files = sorted(output_dir.glob("*.gcode"))
    if result.returncode != 0 or not gcode_files:
        # shutil.rmtree(work_dir, ignore_errors=True)
        raise RuntimeError(
            f"Falha ao fatiar '{input_3mf.name}' (exit={result.returncode}).\n"
            f"STDERR: {result.stderr.strip()}\nSTDOUT: {result.stdout.strip()}"
        )

    if autosize is not None:
        actual_plates = sorted(extract_plate_number(path, 0) for path in gcode_files)
        if actual_plates != list(range(1, len(autosize) + 1)):
            raise RuntimeError("O OrcaSlicer não gerou um G-code para cada altura solicitada.")

    return gcode_files
