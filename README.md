# lootslicer

CLI e módulo Python multiplataforma (**Arch Linux** e **Windows 11**) para fatiamento automatizado via **OrcaSlicer** utilizando os perfis da **Creality K1C (0.4mm)** e cálculo de precificação Shopee por mesa (`plate`).

---

## Requisitos

- **Python 3.10+** (apenas biblioteca padrão, zero dependências externas)
- **OrcaSlicer** instalado no sistema

---

## Uso via CLI

```bash
# Fatiamento padrão (suporte normal(auto) ativado, pintura = 0, lucro = 2)
python lootslicer.py caminho/para/modelo.3mf

# Com custo de pintura (-p) e multiplicador de lucro (-l)
python lootslicer.py caminho/para/modelo.3mf -p 15 -l 2.5

# Desativar suporte automático (-ns / --no-support) para peças já com suporte
python lootslicer.py caminho/para/modelo.3mf -ns

# Saída estruturada em JSON ordenada por mesa (ideal para integração com GUI)
python lootslicer.py caminho/para/modelo.3mf -p 15 -l 2 -ns --json
```

### Opções Disponíveis

| Flag | Padrão | Descrição |
| :--- | :--- | :--- |
| `-p`, `--pintura` | `0.0` | Custo adicional de pintura por mesa (R$) |
| `-l`, `--lucro` | `2.0` | Multiplicador de lucro sobre o custo total |
| `-ns`, `--no-support` | `False` | Desativa o suporte `normal(auto)` forçado |
| `--json` | `False` | Retorna lista JSON ordenada por mesa no `stdout` |
| `--presets-dir` | `./presets` | Pasta contendo o pacote `.orca_printer` da K1C |
| `--orca-path` | Auto | Caminho explícito para o executável `orca-slicer` / `orca-slicer.exe` |
| `--keep-temp` | `False` | Mantém arquivos `.gcode` e logs temporários em `./tmp/` após rodar |

---

## Integração Direta em Python

Para importar diretamente na interface gráfica sem abrir subprocesso:

```python
from pathlib import Path
from lootslicer.cli import run_pipeline

resultados = run_pipeline(
    arquivo_3mf=Path("modelo.3mf"),
    pintura=15.0,
    lucro=2.0,
    no_support=False,
)

for mesa in resultados:
    print(
        f"Mesa {mesa.mesa}: {mesa.tempo_horas:.2f}h | "
        f"{mesa.material_gramas:.2f}g | Venda: R$ {mesa.valor_venda}"
    )
```