# lootslicer_py

Ferramenta CLI (e módulo Python importável) para fatiamento automatizado de modelos `.3mf` (incluindo projetos multi-cor e multi-plate do MakerWorld) e `.stl`/`.obj` usando o **OrcaSlicer CLI (2.5.1+)** com perfis oficiais da **Creality K1C**, além de cálculo opcional de custo, taxas da Shopee e margem por mesa (*plate*).

Compatível com **Arch Linux** e **Windows 11**, sem dependências externas de Python (apenas biblioteca padrão).

## Funcionalidades

* **Normalização automática para filamento único**: remove pintura/segmentação MMU (`paint_color`, `mmu_segmentation`) e converte múltiplas extrusoras para extrusora única em projetos `.3mf`.

* **Injeção direta de perfis planos da Creality K1C**: evita erros de resolução do `PresetBundle` / `.opc` no OrcaSlicer 2.5.1 (`exit=251`) injetando o JSON plano diretamente em `Metadata/project_settings.config`, com paridade exata de tempo e peso em relação à GUI.

* **Suporte a `.stl` e `.obj`**: converte malhas puras em `.3mf` temporário automaticamente antes de aplicar o perfil da K1C.

* **Seleção de filamento**: `PLA`, `PETG` (alias `pet`) e `ABS` (bico `0.4mm`, processo `0.20mm Standard`).

* **Seleção de suporte**: sem suporte (`none`), normal automático (`normal`) e árvore automático (`tree`).

* **Ordenação crescente por peso**: ordena as mesas da mais leve para a mais pesada (deixando a mesa mais pesada na base da saída).

* **Cálculo opcional de precificação Shopee (`-c` / `--calc`)**: por padrão retorna apenas tempo e material por mesa; com `--calc`, aplica *gross-up* por faixa de taxa da Shopee, custo de máquina, desgaste de bico, material, pintura e margem líquida real.

## Requisitos

* **Python 3.9+**

* **OrcaSlicer 2.5.1+** instalado no sistema:

  * **Linux**: executável `orca-slicer` disponível no `PATH` (ou via variável `ORCA_SLICER_BIN` / flag `--orca-path`).

  * **Windows 11**: detectado automaticamente em `Program Files\OrcaSlicer\orca-slicer.exe` (ou informado via `--orca-path` / `ORCA_SLICER_BIN`).

## Estrutura do Projeto

```text
lootslicer_py/
├── lootslicer.py                  # Ponto de entrada CLI
├── lootslicer/
│   ├── __init__.py
│   ├── cli.py                     # Argumentos CLI, orquestração e run_pipeline()
│   ├── slicer.py                  # Normalização .3mf, injeção K1C e chamada ao OrcaSlicer
│   ├── parser.py                  # Extração de tempo e gramas dos .gcode gerados
│   └── calculator.py              # Cálculo de custos, gross-up Shopee e margem líquida
├── presets/
│   ├── k1c_020_pla_flat.json      # Perfil plano: K1C 0.4mm / 0.20mm Standard / Generic PLA
│   ├── k1c_020_petg_flat.json     # Perfil plano: K1C 0.4mm / 0.20mm Standard / Generic PETG
│   └── k1c_020_abs_flat.json      # Perfil plano: K1C 0.4mm / 0.20mm Standard / Generic ABS
└── tmp/                           # Diretório temporário de execução (ignorado pelo Git)
```

## Uso via CLI

```text
python lootslicer.py <arquivo.3mf|arquivo.stl|arquivo.obj> [opções]
```

### Flags disponíveis

| Flag | Curta | Valores / Tipo | Padrão | Descrição |
| :--- | :--- | :--- | :--- | :--- |
| `arquivo` | — | `Path` | *(obrigatório)* | Caminho para o arquivo `.3mf`, `.stl` ou `.obj` |
| `--help` | `-h` | flag | `False` | Mostra as opções e seus valores padrão |
| `--calc` | `-c` | flag | `False` | Calcula e exibe custo, venda com *gross-up* Shopee, taxa e margem líquida |
| `--filament` | `-f` | `pla`, `petg`, `pet`, `abs` | `pla` | Filamento usado no fatiamento (`pet` é alias para `petg`) |
| `--support` | `-s` | `none`, `normal`, `tree` | `normal` | Modo de suporte: sem suporte, `normal(auto)` ou `tree(auto)` |
| `--pintura` | `-p` | `float` | `0.0` | Custo adicional de pintura em reais (R$) — usado com `--calc` |
| `--lucro` | `-l` | `float` | `2.0` | Multiplicador de lucro sobre o custo base — usado com `--calc` |
| `--hour-cost` | `-H` | `float` | `0.8` | Custo hora-máquina em R$/h — usado com `--calc` |
| `--material-price` | `-m` | `float` | `125.0` | Preço do rolo de filamento em R$/kg — usado com `--calc` |
| `--presets-dir` | `-d` | `Path` | Pasta `presets` junto ao programa | Diretório contendo os arquivos `k1c_020_*_flat.json` |
| `--orca-path` | `-o` | `str` | Detecção automática | Caminho manual para o executável do OrcaSlicer |
| `--arrange` | `-a` | `0`, `1` | `0` | `0` preserva a disposição das mesas no fatiamento e `1` força o arranjo |
| `--autosize` | `-u` | 1 a 36 alturas em cm | Desativado | Cria uma cópia proporcional por altura, com uma cópia por mesa |
| `--keep-temp` | `-k` | flag | `False` | Mantém os arquivos temporários (`.3mf` normalizado e `.gcode`) em `./tmp` |
| `--json` | `-j` | flag | `False` | Imprime a saída em JSON estruturado ordenado por peso |

### Exemplos

```text
# Apenas fatiar (PLA + suporte normal automático)
python lootslicer.py modelo.3mf

# Permitir que o OrcaSlicer reorganize os objetos nas mesas
python lootslicer.py modelo.3mf --arrange 1

# Redimensionar um único modelo para quatro alturas em centímetros
python lootslicer.py modelo.stl --autosize 10 15 20 25

# Fatiar e calcular precificação Shopee em PETG com suporte em árvore
python lootslicer.py modelo.3mf -f pet -s tree -c

# ABS sem suporte, com custo de pintura, hora-máquina customizada e saída JSON
python lootslicer.py miniatura.stl -f abs -s none -c -p 15.0 --hour-cost 3.5 --json

# Windows 11 especificando o caminho do OrcaSlicer
python lootslicer.py C:\modelos\peca.3mf --orca-path "C:\Program Files\OrcaSlicer\orca-slicer.exe"
```

Com `--autosize`, informe o arquivo antes da opção. O arquivo deve conter um único modelo com uma única instância. Cada mesa recebe uma altura, na ordem informada. O redimensionamento usa a geometria e a orientação do modelo original e aplica o preset selecionado ao novo projeto.

O Lootslicer verifica o encaixe das cópias antes de fatiar. Se uma altura exceder o espaço de impressão, o erro identifica a mesa e a altura solicitada. Use `--keep-temp` para conservar o projeto gerado e `--json` para incluir `altura_cm` nos resultados. O redimensionamento requer o arranjo padrão `--arrange 0` para manter uma altura por mesa.

### Exemplos de saída

Sem `--calc` (padrão):

```text
Config: Bico 0.4mm | Camada 0.20mm | Filamento: PLA | Suporte: normal(auto)

Mesa │ Tempo: 0.19h
 01  │ Material: 3.78g
```

Com `-c` / `--calc`:

```text
Config: Bico 0.4mm | Camada 0.20mm | Filamento: PLA | Suporte: normal(auto)

Mesa │ Tempo: 0.19h | Material: 3.78g
 01  │ Custo: R$ 0.64 | Líquido: R$ 1.42 | Venda: R$ 6.77 | Taxa Shopee: R$ 5.35 | Lucro: R$ 0.77 | Margem: 11.4%
```

## Uso como módulo Python (integração com GUI / ERP)

```python
from pathlib import Path
from lootslicer.cli import run_pipeline

resultados = run_pipeline(
    arquivo_3mf=Path("modelo.3mf"),
    filament="petg",
    support="tree",
    calc=True,
    pintura=0.0,
    lucro=2.0,
)

for mesa in resultados:
    print(mesa.mesa, mesa.tempo_horas, mesa.material_gramas, mesa.valor_venda)
```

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