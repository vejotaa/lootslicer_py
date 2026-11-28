from dataclasses import dataclass


@dataclass(frozen=True)
class OrcamentoMesa:
    mesa: int
    arquivo_gcode: str
    tempo_horas: float
    material_gramas: float
    custo: float
    valor_base: int
    valor_venda: int
    taxa_shopee: int
    margem: float
    bico_mm: str = "0.4"
    camada_mm: str = "0.20"
    filamento: str = "PLA"
    suporte: str = "normal(auto)"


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

    taxa_shopee_porcentagem = 1.0
    taxa_shopee_fixa = 0.0

    valor_base = int(custo * lucro)
    valor_venda_inicial = valor_base * taxa_shopee_porcentagem + taxa_shopee_fixa

    if valor_venda_inicial < 79.99:
        taxa_shopee_fixa = 4.0
        taxa_shopee_porcentagem = 1.2
    elif 79.99 < valor_venda_inicial < 99.99:
        taxa_shopee_fixa = 16.0
        taxa_shopee_porcentagem = 1.14
    elif 99.99 < valor_venda_inicial < 199.99:
        taxa_shopee_fixa = 20.0
        taxa_shopee_porcentagem = 1.14

    valor_venda = int((valor_venda_inicial * taxa_shopee_porcentagem + taxa_shopee_fixa) * fail_rate)
    margem = 1.0 - (valor_base / valor_venda) if valor_venda > 0 else 0.0
    taxa_shopee = valor_venda - valor_base

    return OrcamentoMesa(
        mesa=mesa,
        arquivo_gcode=arquivo_gcode,
        tempo_horas=round(printing_time, 4),
        material_gramas=round(material_usage, 2),
        custo=round(custo, 2),
        valor_base=valor_base,
        valor_venda=valor_venda,
        taxa_shopee=taxa_shopee,
        margem=round(margem, 2),
        bico_mm=bico_mm,
        camada_mm=camada_mm,
        filamento=filamento,
        suporte=suporte,
    )