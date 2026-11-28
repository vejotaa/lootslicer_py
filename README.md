# lootslicer_py

Ferramenta CLI (e módulo Python importável) para fatiamento automatizado de modelos `.3mf` (incluindo projetos multi-cor e multi-plate do MakerWorld) e `.stl`/`.obj` usando o **OrcaSlicer CLI (2.5.1+)** com perfis oficiais da **Creality K1C**, além de cálculo automático de custo, taxas da Shopee e margem por mesa (*plate*).

Compatível com **Arch Linux** e **Windows 11**, sem dependências externas de Python (apenas biblioteca padrão).

---

## Funcionalidades

- **Normalização automática para filamento único**: remove pintura/segmentação MMU (`paint_color`, `mmu_segmentation`) e converte múltiplas extrusoras para extrusora única em projetos `.3mf`.
- **Injeção direta de perfis planos da Creality K1C**: evita erros de resolução do `PresetBundle` / `.opc` no OrcaSlicer 2.5.1 (`exit=251`) injetando o JSON plano diretamente em `Metadata/project_settings.config`, com paridade exata de tempo e peso em relação à GUI.
- **Suporte a `.stl` e `.obj`**: converte malhas puras em `.3mf` temporário automaticamente antes de aplicar o perfil da K1C.
- **Seleção de filamento**: `PLA`, `PETG` (alias `pet`) e `ABS` (bico `0.4mm`, processo `0.20mm Standard`).
- **Seleção de suporte**: sem suporte (`none`), normal automático (`normal`) e árvore automático (`tree`).
- **Precificação Shopee por mesa**: calcula custo de máquina, desgaste de bico, material, pintura, taxa Shopee (faixas de valor) e margem, com saída legível ou em `--json` para integração com GUI/ERP.

---

## Requisitos

- **Python 3.9+**
- **OrcaSlicer 2.5.1+** instalado no sistema:
  - **Linux**: executável `orca-slicer` disponível no `PATH` (ou via variável `ORCA_SLICER_BIN` / flag `--orca-path`).
  - **Windows 11**: detectado automaticamente em `Program Files\OrcaSlicer\orca-slicer.exe` (ou informado via `--orca-path` / `ORCA_SLICER_BIN`).

---

## Estrutura do Projeto

```text
lootslicer_py/
├── lootslicer.py                  # Ponto de entrada CLI
├── lootslicer/
│   ├── __init__.py
│   ├── cli.py                     # Argumentos CLI, orquestração e run_pipeline()
│   ├── slicer.py                  # Normalização .3mf, injeção K1C e chamada ao OrcaSlicer
│   ├── parser.py                  # Extração de tempo e gramas dos .gcode gerados
│   └── calculator.py              # Cálculo de custos, taxas Shopee e margem
├── presets/
│   ├── k1c_020_pla_flat.json      # Perfil plano: K1C 0.4mm / 0.20mm Standard / Generic PLA
│   ├── k1c_020_petg_flat.json     # Perfil plano: K1C 0.4mm / 0.20mm Standard / Generic PETG
│   └── k1c_020_abs_flat.json      # Perfil plano: K1C 0.4mm / 0.20mm Standard / Generic ABS
└── tmp/                           # Diretório temporário de execução (ignorado pelo Git)
```

---

## Uso via CLI

```bash
python lootslicer.py <arquivo.3mf|arquivo.stl> [opções]
```

### Flags disponíveis

| Flag | Curta | Valores / Tipo | Padrão | Descrição |
| :--- | :---: | :--- | :--- | :--- |
| `arquivo` | — | `Path` | *(obrigatório)* | Caminho para o arquivo `.3mf` ou `.stl` |
| `--filament` | `-f` | `pla`, `petg`, `pet`, `abs` | `pla` | Filamento usado no fatiamento (`pet` é alias para `petg`) |
| `--support` | `-s` | `none`, `normal`, `tree` | `normal` | Modo de suporte: sem suporte, `normal(auto)` ou `tree(auto)` |
| `--pintura` | `-p` | `float` | `0.0` | Custo adicional de pintura em reais (R$) |
| `--lucro` | `-l` | `float` | `2.0` | Multiplicador de lucro sobre o custo base |
| `--presets-dir` | — | `Path` | `./presets` | Diretório contendo os arquivos `k1c_020_*_flat.json` |
| `--orca-path` | — | `str` | `None` | Caminho manual para o executável do OrcaSlicer |
| `--keep-temp` | — | flag | `False` | Mantém os arquivos temporários (`.3mf` normalizado e `.gcode`) em `./tmp` |
| `--json` | — | flag | `False` | Imprime a saída em JSON estruturado ordenado por mesa |

### Exemplos

```bash
# Padrão (PLA + suporte normal automático)
python lootslicer.py modelo.3mf

# PETG (usando alias 'pet') com suporte em árvore
python lootslicer.py modelo.3mf -f pet -s tree

# ABS sem suporte, com custo de pintura e saída JSON
python lootslicer.py miniatura.stl -f abs -s none -p 15.0 --json

# Windows 11 especificando o caminho do OrcaSlicer
python lootslicer.py C:\modelos\peca.3mf --orca-path "C:\Program Files\OrcaSlicer\orca-slicer.exe"
```

### Exemplo de saída

```text
Config: Bico 0.4mm | Camada 0.20mm | Filamento: PLA | Suporte: normal(auto)
Mesa 1 | Tempo: 0.19h | Material: 3.78g
Custo: R$ 0.64 | Base: R$ 1 | Venda: R$ 5 | Taxa Shopee: R$ 4 | Margem: 0.80
```

---

## Uso como módulo Python (integração com GUI / ERP)

```python
from pathlib import Path
from lootslicer.cli import run_pipeline

resultados = run_pipeline(
    arquivo_3mf=Path("modelo.3mf"),
    pintura=0.0,
    lucro=2.0,
    filament="petg",
    support="tree",
)

for mesa in resultados:
    print(mesa.mesa, mesa.tempo_horas, mesa.material_gramas, mesa.valor_venda)
```

---

## Como atualizar ou gerar os presets planos (`presets/k1c_020_*_flat.json`)

Caso queira atualizar os perfis para uma nova versão do OrcaSlicer ou ajustar parâmetros base da K1C:

1. Abra o OrcaSlicer na GUI e adicione um objeto simples na mesa (ex.: um cubo primitivo).
2. Selecione a impressora **Creality K1C 0.4 nozzle**, o processo **0.20mm Standard @Creality K1C** e o filamento desejado (`Generic PLA`, `Generic PETG` ou `Generic ABS`).
3. Salve o projeto com **File → Save Project As... (`Ctrl + S`)** como `.3mf` (ex.: `/tmp/k1c_template_pla.3mf`).
4. Extraia o `Metadata/project_settings.config` para a pasta `presets/`:

```bash
unzip -p /tmp/k1c_template_pla.3mf  Metadata/project_settings.config > presets/k1c_020_pla_flat.json
unzip -p /tmp/k1c_template_petg.3mf Metadata/project_settings.config > presets/k1c_020_petg_flat.json
unzip -p /tmp/k1c_template_abs.3mf  Metadata/project_settings.config > presets/k1c_020_abs_flat.json
```