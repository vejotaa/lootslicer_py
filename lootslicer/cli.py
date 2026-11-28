import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import List, Optional

from .calculator import OrcamentoMesa, calcular_orcamento
from .parser import extract_plate_number, parse_gcode_metrics
from .slicer import slice_3mf


def run_pipeline(
    arquivo_3mf: Path,
    pintura: float = 0.0,
    lucro: float = 2.0,
    no_support: bool = False,
    orca_path: Optional[str] = None,
    preset_path: Optional[Path] = None,
) -> List[OrcamentoMesa]:
    """Função principal importável diretamente pela GUI do sistema maior."""
    gcode_files = slice_3mf(
        input_3mf=arquivo_3mf,
        no_support=no_support,
        orca_path=orca_path,
        preset_override=preset_path,
    )

    work_dir = gcode_files[0].parent.parent
    try:
        # Ordena numericamente pelo número da mesa (Mesa 1, Mesa 2, ..., Mesa 10)
        indexed = [
            (extract_plate_number(path, idx + 1), path)
            for idx, path in enumerate(gcode_files)
        ]
        indexed.sort(key=lambda item: item[0])

        resultados: List[OrcamentoMesa] = []
        for mesa_num, gcode_path in indexed:
            tempo_h, material_g = parse_gcode_metrics(gcode_path)
            orcamento = calcular_orcamento(
                mesa=mesa_num,
                arquivo_gcode=gcode_path.name,
                printing_time=tempo_h,
                material_usage=material_g,
                pintura_cost=pintura,
                lucro=lucro,
            )
            resultados.append(orcamento)

        return resultados
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lootslicer",
        description="Fatiamento automatizado via OrcaSlicer (K1C) e cálculo de precificação Shopee.",
    )
    parser.add_argument("arquivo", type=Path, help="Caminho para o arquivo .3mf")
    parser.add_argument(
        "-p", "--pintura",
        type=float,
        default=0.0,
        help="Custo da pintura (padrão: 0)",
    )
    parser.add_argument(
        "-l", "--lucro",
        type=float,
        default=2.0,
        help="Multiplicador de lucro (padrão: 2)",
    )
    parser.add_argument(
        "-ns", "--no-support",
        action="store_true",
        help="Desativa o suporte automático normal(auto) para modelos já com suporte",
    )
    parser.add_argument(
        "--preset",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "presets" / "k1c_override.json",
        help="Caminho opcional para JSON de override de preset",
    )
    parser.add_argument(
        "--orca-path",
        type=str,
        default=None,
        help="Caminho manual para o executável do OrcaSlicer (útil no Windows)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Imprime a saída em JSON estruturado ordenado por mesa (para integração)",
    )

    args = parser.parse_args(argv)

    try:
        resultados = run_pipeline(
            arquivo_3mf=args.arquivo,
            pintura=args.pintura,
            lucro=args.lucro,
            no_support=args.no_support,
            orca_path=args.orca_path,
            preset_path=args.preset if args.preset.is_file() else None,
        )
    except Exception as exc:
        print(f"Erro: {exc}", file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps([r.__dict__ for r in resultados], indent=2, ensure_ascii=False))
        return 0

    for r in resultados:
        print(
            f"Mesa {r.mesa} | Tempo: {r.tempo_horas:.2f}h | Material: {r.material_gramas:.2f}g | "
            f"Custo: R$ {r.custo:.2f} | Base: R$ {r.valor_base} | "
            f"Venda: R$ {r.valor_venda} | Taxa Shopee: R$ {r.taxa_shopee} | Margem: {r.margem:.2f}"
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())