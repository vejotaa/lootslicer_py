import argparse
from dataclasses import dataclass
import json
import shutil
import sys
from pathlib import Path
from typing import List, Optional, Sequence, Union

from .autosize import MAX_AUTOSIZE_PLATES
from .calculator import OrcamentoMesa, calcular_orcamento
from .parser import extract_plate_number, parse_gcode_metrics
from .slicer import get_support_label, normalize_filament, normalize_support, slice_3mf


@dataclass(frozen=True)
class ResultadoMesa:
    mesa: int
    arquivo_gcode: str
    tempo_horas: float
    material_gramas: float
    bico_mm: str = "0.4"
    camada_mm: str = "0.20"
    filamento: str = "PLA"
    suporte: str = "normal(auto)"


def run_pipeline(
    arquivo_3mf: Path,
    pintura: float = 0.0,
    lucro: float = 2.0,
    filament: str = "pla",
    support: str = "normal",
    calc: bool = False,
    hour_cost: float = 0.8,
    material_price: float = 125.0,
    orca_path: Optional[str] = None,
    presets_dir: Optional[Path] = None,
    keep_temp: bool = False,
    arrange: int = 0,
    autosize: Optional[Sequence[float]] = None,
) -> List[Union[ResultadoMesa, OrcamentoMesa]]:
    """Função principal importável diretamente pela GUI do sistema maior."""
    norm_filament = normalize_filament(filament)
    norm_support = normalize_support(support)
    support_label = get_support_label(norm_support)

    gcode_files = slice_3mf(
        input_3mf=arquivo_3mf,
        filament=norm_filament,
        support=norm_support,
        orca_path=orca_path,
        presets_dir=presets_dir,
        arrange=arrange,
        autosize=autosize,
    )

    work_dir = gcode_files[0].parent.parent
    try:
        indexed = [
            (extract_plate_number(path, idx + 1), path)
            for idx, path in enumerate(gcode_files)
        ]
        indexed.sort(key=lambda item: item[0])

        resultados: List[Union[ResultadoMesa, OrcamentoMesa]] = []
        for mesa_num, gcode_path in indexed:
            tempo_h, material_g = parse_gcode_metrics(gcode_path)
            if calc:
                item: Union[ResultadoMesa, OrcamentoMesa] = calcular_orcamento(
                    mesa=mesa_num,
                    arquivo_gcode=gcode_path.name,
                    printing_time=tempo_h,
                    material_usage=material_g,
                    pintura_cost=pintura,
                    lucro=lucro,
                    material_price=material_price,
                    printing_timecost=hour_cost,
                    bico_mm="0.4",
                    camada_mm="0.20",
                    filamento=norm_filament.upper(),
                    suporte=support_label,
                )
            else:
                item = ResultadoMesa(
                    mesa=mesa_num,
                    arquivo_gcode=gcode_path.name,
                    tempo_horas=round(tempo_h, 4),
                    material_gramas=round(material_g, 2),
                    bico_mm="0.4",
                    camada_mm="0.20",
                    filamento=norm_filament.upper(),
                    suporte=support_label,
                )
            resultados.append(item)

        resultados.sort(key=lambda r: (r.material_gramas, r.mesa))
        return resultados
    finally:
        if not keep_temp:
            shutil.rmtree(work_dir, ignore_errors=True)
            try:
                work_dir.parent.rmdir()
            except OSError:
                pass


def _format_plate_block(
    r: Union[ResultadoMesa, OrcamentoMesa], altura_cm: Optional[float] = None,
) -> str:
    """Formata uma mesa em duas colunas (Mesa/número à esquerda, dados à direita)."""
    num_str = f"{r.mesa:02d}".center(4)
    if isinstance(r, OrcamentoMesa):
        line_top = f"Mesa │ Tempo: {r.tempo_horas:.2f}h | Material: {r.material_gramas:.2f}g"
        line_bot = (
            f"{num_str} │ Custo: R$ {r.custo:.2f} | Líquido: R$ {r.valor_base:.2f} | "
            f"Venda: R$ {r.valor_venda:.2f} | Taxa Shopee: R$ {r.taxa_shopee:.2f} | "
            f"Lucro: R$ {r.lucro_liquido:.2f} | Margem: {r.margem:.1f}%"
        )
    else:
        line_top = f"Mesa │ Tempo: {r.tempo_horas:.2f}h"
        line_bot = f"{num_str} │ Material: {r.material_gramas:.2f}g"
    if altura_cm is not None:
        line_top += f" | Altura: {altura_cm:g} cm"
    return f"{line_top}\n{line_bot}"


def _format_hours_hm(hours: float) -> str:
    """Converte horas decimais em formato HHhMMm arredondando para o minuto mais próximo."""
    total_minutes = round(hours * 60)
    h, m = divmod(total_minutes, 60)
    return f"{h}h{m:02d}m"


def _format_summary(resultados: List[Union[ResultadoMesa, OrcamentoMesa]]) -> str:
    """Gera o bloco de soma total ao final das mesas."""
    total_tempo = sum(r.tempo_horas for r in resultados)
    total_material = sum(r.material_gramas for r in resultados)

    if resultados and isinstance(resultados[0], OrcamentoMesa):
        total_custo = sum(r.custo for r in resultados if isinstance(r, OrcamentoMesa))
        total_venda = sum(r.valor_venda for r in resultados if isinstance(r, OrcamentoMesa))
        total_lucro = sum(r.lucro_liquido for r in resultados if isinstance(r, OrcamentoMesa))
        return (
            f"Total │ Tempo: {total_tempo:.2f}h ({_format_hours_hm(total_tempo)}) "
            f"| Material: {total_material:.2f}g | Custo: R$ {total_custo:.2f} "
            f"| Venda: R$ {total_venda:.2f} | Lucro: R$ {total_lucro:.2f}"
        )

    return (
        f"Total │ Tempo: {total_tempo:.2f}h ({_format_hours_hm(total_tempo)}) "
        f"| Material: {total_material:.2f}g"
    )


def main(argv: Optional[List[str]] = None) -> int:
    default_presets_dir = Path(__file__).resolve().parent.parent / "presets"

    parser = argparse.ArgumentParser(
        prog="lootslicer",
        description="Fatiamento automatizado via OrcaSlicer (K1C) com cálculo opcional de precificação Shopee.",
        add_help=False,
    )
    parser.add_argument(
        "-h", "--help", action="help",
        help="Mostra esta lista e sai (sem valor, desativado por padrão).",
    )
    parser.add_argument("arquivo", type=Path, help="Caminho para o arquivo .3mf, .stl ou .obj (obrigatório)")
    parser.add_argument(
        "-c", "--calc",
        action="store_true",
        help="Calcula custos e preços Shopee (sem valor, desativado por padrão).",
    )
    parser.add_argument(
        "-p", "--pintura",
        type=float,
        metavar="NÚMERO",
        default=0.0,
        help="Custo da pintura (usado com --calc; padrão: 0)",
    )
    parser.add_argument(
        "-l", "--lucro",
        type=float,
        metavar="NÚMERO",
        default=2.0,
        help="Multiplicador de lucro (usado com --calc; padrão: 2)",
    )
    parser.add_argument(
        "-f", "--filament",
        type=str.lower,
        choices=["pla", "petg", "pet", "abs"],
        default="pla",
        help="Filamento para fatiamento: pla, petg (alias: pet) ou abs (padrão: pla)",
    )
    parser.add_argument(
        "-s", "--support",
        type=str.lower,
        choices=["none", "normal", "tree"],
        default="normal",
        help="Tipo de suporte: none (sem suporte), normal (auto) ou tree (auto) (padrão: normal)",
    )
    parser.add_argument(
        "-H", "--hour-cost",
        type=float,
        metavar="NÚMERO",
        default=0.8,
        help="Custo hora-máquina em R$/h (usado com --calc; padrão: 0.80)",
    )
    parser.add_argument(
        "-m", "--material-price",
        type=float,
        metavar="NÚMERO",
        default=125.0,
        help="Preço do rolo de filamento em R$/kg (usado com --calc; padrão: 125.00)",
    )
    parser.add_argument(
        "-d", "--presets-dir",
        type=Path,
        metavar="DIRETÓRIO",
        default=default_presets_dir,
        help="Diretório dos presets da K1C (padrão: pasta presets junto ao programa).",
    )
    parser.add_argument(
        "-a", "--arrange",
        type=int,
        choices=(0, 1),
        default=0,
        help="Arranjo no fatiamento: 0 preserva a disposição das mesas (padrão), 1 força o arranjo",
    )
    parser.add_argument(
        "-u", "--autosize",
        nargs="+",
        type=float,
        metavar="CM",
        help=(f"Cria uma mesa por altura em cm (1 a {MAX_AUTOSIZE_PLATES} valores positivos). "
              "Informe o arquivo primeiro e use arranjo 0 (padrão: desativado)."),
    )
    parser.add_argument(
        "-o", "--orca-path",
        type=str,
        metavar="CAMINHO",
        help="Caminho para o executável do OrcaSlicer (padrão: detecção automática).",
    )
    parser.add_argument(
        "-k", "--keep-temp",
        action="store_true",
        help="Mantém arquivos temporários em tmp (sem valor, desativado por padrão).",
    )
    parser.add_argument(
        "-j", "--json",
        action="store_true",
        dest="as_json",
        help="Imprime os resultados em JSON (sem valor, desativado por padrão).",
    )

    args = parser.parse_args(argv)

    try:
        resultados = run_pipeline(
            arquivo_3mf=args.arquivo,
            pintura=args.pintura,
            lucro=args.lucro,
            filament=args.filament,
            support=args.support,
            calc=args.calc,
            hour_cost=args.hour_cost,
            material_price=args.material_price,
            orca_path=args.orca_path,
            presets_dir=args.presets_dir,
            keep_temp=args.keep_temp,
            arrange=args.arrange,
            autosize=args.autosize,
        )
    except Exception as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1

    if args.as_json:
        rows = [vars(r).copy() for r in resultados]
        if args.autosize is not None:
            for row in rows:
                row["altura_cm"] = args.autosize[row["mesa"] - 1]
        print(json.dumps(rows, indent=2, ensure_ascii=False))
        return 0

    first = resultados[0]
    header = (
        f"\nConfig: Bico {first.bico_mm}mm | Camada {first.camada_mm}mm | "
        f"Filamento: {first.filamento} | Suporte: {first.suporte}"
    )

    blocos = [
        _format_plate_block(r, args.autosize[r.mesa - 1] if args.autosize is not None else None)
        for r in resultados
    ]
    resumo = _format_summary(resultados)
    print(header + "\n\n" + "\n\n".join(blocos) + "\n\n" + resumo)
    return 0


if __name__ == "__main__":
    sys.exit(main())
