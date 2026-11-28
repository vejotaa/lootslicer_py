from dataclasses import dataclass
from typing import List, Tuple


# Faixas de taxa da Shopee: (limite_superior_venda, taxa_fixa_reais, comissao_percentual)
SHOPEE_TIERS: List[Tuple[float, float, float]] = [
    (79.99, 4.0, 0.20),
    (99.99, 16.0, 0.14),
    (199.99, 20.0, 0.14),
    (float("inf"), 26.0, 0.14),
]


@dataclass(frozen=True)
class OrcamentoMesa:
    mesa: int
    arquivo_gcode: str
    tempo_horas: float
    material_gramas: float
    custo: float
    valor_base: float
    valor_venda: float
    taxa_shopee: float
    lucro_liquido: float
    margem: float
    bico_mm: str = "0.4"
    camada_mm: str = "0.20"
    filamento: str = "PLA"
    suporte: str = "normal(auto)"


def _calcular_gross_up_shopee(valor_liquido_alvo: float) -> Tuple[float, float]:
    """
    Calcula o preço de venda (gross-up) para que o valor recebido após taxa fixa + %
    da Shopee seja exatamente `valor_liquido_alvo`.
    Retorna (valor_venda, taxa_shopee).
    """
    for limite, taxa_fixa, comissao in SHOPEE_TIERS:
        venda = (valor_liquido_alvo + taxa_fixa) / (1.0 - comissao)
        if venda < limite:
            taxa_shopee = venda - valor_liquido_alvo
            return venda, taxa_shopee

    # Fallback defensivo (nunca atingido devido ao float("inf"))
    _, taxa_fixa, comissao = SHOPEE_TIERS[-1]
    venda = (valor_liquido_alvo + taxa_fixa) / (1.0 - comissao)
    return venda, venda - valor_liquido_alvo


def calcular_orcamento(
    mesa: int,
    arquivo_gcode: str,
    printing_time: float,
    material_usage: float,
    pintura_cost: float = 0.0,
    lucro: float = 2.0,
    material_price: float = 125.0,
    fail_rate: float = 1.1,
    printing_timecost: float = 0.8,
    bico_mm: str = "0.4",
    camada_mm: str = "0.20",
    filamento: str = "PLA",
    suporte: str = "normal(auto)",
) -> OrcamentoMesa:
    nozzle_cost = (material_usage * 25.0) / 5000.0
    material_cost = material_usage * (material_price / 1000.0)

    custo = (printing_time * printing_timecost) + nozzle_cost + material_cost + pintura_cost

    # Valor líquido alvo que precisa cair na conta (custo * multiplicador * margem de falha)
    valor_base = custo * lucro * fail_rate
    valor_venda, taxa_shopee = _calcular_gross_up_shopee(valor_base)

    lucro_liquido = valor_base - custo
    margem = (lucro_liquido / valor_venda) * 100.0 if valor_venda > 0 else 0.0

    return OrcamentoMesa(
        mesa=mesa,
        arquivo_gcode=arquivo_gcode,
        tempo_horas=round(printing_time, 4),
        material_gramas=round(material_usage, 2),
        custo=round(custo, 2),
        valor_base=round(valor_base, 2),
        valor_venda=round(valor_venda, 2),
        taxa_shopee=round(taxa_shopee, 2),
        lucro_liquido=round(lucro_liquido, 2),
        margem=round(margem, 2),
        bico_mm=bico_mm,
        camada_mm=camada_mm,
        filamento=filamento,
        suporte=suporte,
    )