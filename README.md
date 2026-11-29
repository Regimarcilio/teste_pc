<h1 align="center">Validador de Pré-Instalação</h1>

<div align="center">
  <strong>Decida se a máquina está apta a receber o sistema operacional — antes de instalar.</strong><br>
  <em>Gates críticos, detecção bare-metal, JSON estável, Terraform e ISO bootável.</em>
</div>

<br>

<div align="center">
  <img src="https://img.shields.io/badge/versão-2.0.0-blue" alt="Versão">
  <img src="https://img.shields.io/badge/licença-MIT-purple" alt="Licença">
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB" alt="Python">
  <a href="https://github.com/Regimarcilio/teste_pc/actions/workflows/ci.yml"><img src="https://github.com/Regimarcilio/teste_pc/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
</div>

---

## O problema

Instalar um sistema operacional em uma máquina que não atende aos requisitos
mínimos gera retrabalho, chamados e hardware subutilizado. Medir isso "no olho"
não escala para um laboratório ou um lote de máquinas.

Este projeto entrega um **veredito reproduzível** (`0`/`1`/`2`), um **relatório
JSON versionado** e três formas de uso: linha de comando, execução remota via
Terraform e ISO bootável baseado no SystemRescue.

## O que mudou na 2.0

| Problema na 1.x | Correção na 2.0 |
| --- | --- |
| RAM detectada como `0.0` e máquina aprovada | Cadeia `/proc/meminfo` → sysfs → `dmidecode`, sem retorno antecipado |
| Aprovação por score (4/6 checks passavam) | **Gate crítico**: qualquer falha crítica reprova, independente do score |
| `python -m validator` quebrado | `__main__.py` + console script `validate-preinstall` |
| Bootstrap com URL placeholder e `source` de saída | Download com SHA256 obrigatório, `mktemp`, decisão por exit code |
| Terraform com HCL inválido | `data "external"` + SSH sem root + verificação SHA256 remota |
| ISO que não bootava | Remaster verificado do SystemRescue 13.03 via `sysrescue-customize` |
| README com métricas não verificadas | Números medidos em [`docs/FIELD_REPORT.md`](docs/FIELD_REPORT.md) |

## Requisitos

- **Python 3.10+** (execução a partir do código e desenvolvimento).
- **Linux x86_64** para o binário publicado e para o modo bare-metal.
- **Terraform 1.5+** e OpenSSH para orquestração remota.
- **xorriso + squashfs-tools** (ou Docker) para gerar o ISO.

O modo host também roda em Windows e macOS a partir do código; o binário
distribuído é Linux.

## Instalação

### A partir do código

```bash
git clone https://github.com/Regimarcilio/teste_pc.git
cd teste_pc
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
pip install -e . --no-deps

validate-preinstall --version
```

### Binário standalone

Baixe o artefato do release (ou gere com `make build`) e confira o checksum:

```bash
sha256sum -c validate-preinstall.sha256
./validate-preinstall --version
```

O binário é um `onefile` do PyInstaller: não exige Python instalado, mas exige
glibc compatível (foi construído em Ubuntu 24.04, glibc 2.39). Para alvos mais
antigos, gere o binário na distribuição mais antiga que você precisa suportar.

### Bootstrap seguro

O script baixa (ou usa) o validador, **exige SHA256**, executa e decide pelo
código de saída:

```bash
VALIDATOR_SHA256="<sha256 publicado>"
sudo bash scripts/bootstrap_install.sh \
  --url https://exemplo.com/validate-preinstall \
  --sha256 "$VALIDATOR_SHA256"
```

Opções úteis:

```bash
# usar um binário já presente (ex.: /run/validator/validate_preinstall)
sudo bash scripts/bootstrap_install.sh --validator /run/validator/validate_preinstall --sha256 "$SHA"

# apenas verificar download e integridade
bash scripts/bootstrap_install.sh --url https://... --sha256 "$SHA" --dry-run

# enviar o JSON para uma API interna
sudo bash scripts/bootstrap_install.sh --url https://... --sha256 "$SHA" \
  --api-url https://inventario.exemplo.com

# laboratório isolado (HTTP)
sudo bash scripts/bootstrap_install.sh --url http://10.0.0.5/validate-preinstall \
  --sha256 "$SHA" --allow-http
```

O bootstrap **nunca** interpreta a saída do validador como shell: a decisão vem
do exit code.

## Uso

```bash
# modo host: máquina com sistema operacional
validate-preinstall

# modo bare-metal: initramfs/USB, sem SO instalado
validate-preinstall --mode baremetal

# JSON para CI/CD
validate-preinstall --json --save report.json

# formato consumido pelo Terraform
validate-preinstall --format terraform-external

# requisitos diferentes
validate-preinstall --min-ram 16 --min-disk 40 --min-cpu 4

# saída limpa para scripts
validate-preinstall --quiet --json
```

### Códigos de saída

| Código | Significado | Decisão |
| --- | --- | --- |
| `0` | Todos os requisitos críticos atendidos | Instalar |
| `1` | Algum requisito crítico não atendido (ou erro de execução) | Não instalar |
| `2` | Apto, mas com avisos (requisitos recomendados) | Instalar com ressalvas |
| `130` | Interrompido pelo usuário (Ctrl+C) | Abortar |

### Opções principais

| Opção | Padrão | Descrição |
| --- | --- | --- |
| `--mode {auto,host,baremetal}` | `host` no console script; `baremetal` no binário | Modo de validação |
| `--format {human,json,terraform-external}` | `human` | Formato de saída |
| `--json` | — | Atalho para `--format json` |
| `--save [PATH]` | `validation_report.json` | Salva o relatório JSON |
| `--min-ram GB` | `8` | RAM mínima |
| `--min-disk GB` | `20` | Disco mínimo |
| `--min-cpu N` | `2` | Núcleos físicos mínimos |
| `--path DIR` | `/` | Ponto de montagem (modo host) |
| `--disk-device DEV` | auto | Disco alvo (modo bare-metal) |
| `--skip-optional` | — | Pula MySQL, VS Code e navegador |
| `--quiet` | — | Não imprime a saída humana |

## Regras de aprovação

O veredito **não** é uma média. Cada check tem uma severidade:

| Severidade | Efeito |
| --- | --- |
| `critical` | Falha reprova a máquina (`valid=false`, exit `1`) |
| `warning` | Falha gera aviso (`valid=true`, exit `2`) |
| `info` / `advisory` | Não altera o veredito; aparece no relatório |

Checks críticos no modo host: RAM, disco livre, SO, Python e arquitetura.
No modo bare-metal: RAM, disco total, CPU e arquitetura. UEFI é **advisory**
(não reprova). O score 0–100 continua no relatório, mas é apenas informativo.

## Formato JSON (schema 2.0)

```json
{
  "schema_version": "2.0",
  "version": "2.0.0",
  "mode": "baremetal",
  "status": "error",
  "valid": false,
  "score": 64.3,
  "timestamp": "2026-11-29T12:47:44+00:00",
  "checks": {
    "ram": {
      "name": "RAM",
      "passed": false,
      "value": 7.63,
      "required": ">= 8.0 GB",
      "message": "[ERRO] RAM: 7.63 GB (mínimo: 8.0 GB) - insuficiente.",
      "severity": "critical",
      "advisory": false,
      "recommendation": "Aumentar a RAM para pelo menos 8.0 GB (atual: 7.63 GB)."
    }
  },
  "recommendations": ["Aumentar a RAM para pelo menos 8.0 GB (atual: 7.63 GB)."],
  "metadata": {
    "hardware": { "ram_gb": 7.63, "cpu_cores": 2, "disk_gb": 476.95 },
    "detection_errors": []
  }
}
```

O `schema_version` é independente da versão do programa. Consumidores devem
checar `schema_version` antes de interpretar campos.

## Terraform

O módulo em [`terraform/`](terraform/) usa `data "external"` para executar
[`scripts/remote_validate.sh`](scripts/remote_validate.sh) em cada host. O script:

1. abre SSH com usuário dedicado (padrão `validator`, **não root**);
2. cria um diretório temporário remoto com `mktemp`;
3. copia o binário e confere o SHA256 **no host remoto**;
4. executa em modo bare-metal e devolve JSON plano (todas as chaves string);
5. remove o diretório temporário ao final.

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
# edite pc_ips, ssh_private_key_path e ssh_port
terraform init
terraform plan
terraform apply
```

Saídas: `validation` (por host), `valid_count`, `failed_hosts` e
`install_approved`. A política padrão aprova por maioria; use
`require_all_valid = true` para exigir 100%. O recurso `terraform_data.install_gate`
só existe quando a política é satisfeita — substitua o `local-exec` pelo seu
provisionador real.

## ISO bootável

O ISO é um **SystemRescue 13.03 remasterizado** (boot BIOS e UEFI preservados),
com o validador em `/opt/validator` e um autorun que executa a validação no boot.

```bash
# requer xorriso + squashfs-tools; ou use --docker
bash scripts/build_iso.sh --docker

# gravar em USB (confira o dispositivo com lsblk antes!)
sudo dd if=dist/validate-preinstall-2.0.0-systemrescue-13.03-amd64.iso \
  of=/dev/sdX bs=4M status=progress oflag=sync
```

Parâmetros opcionais no kernel cmdline:

| Parâmetro | Efeito |
| --- | --- |
| `validator.min_ram=8` | RAM mínima em GB |
| `validator.min_disk=20` | Disco mínimo em GB |
| `validator.min_cpu=2` | Núcleos físicos mínimos |
| `validator.api=https://...` | Envia o JSON para `<api>/validation` |
| `validator.allow_http=1` | Permite HTTP (somente laboratório) |
| `validator.poweroff=1` | Desliga ao final (automação) |

O ISO oficial é verificado por SHA256 antes do remaster; o binário é conferido
novamente pelo autorun antes de executar. O relatório fica em
`/var/log/validate-preinstall.json`.

## Simulação

A simulação usa o **mesmo motor de regras** da produção, com hardware injetado:

```bash
python3 scripts/simulate_validation.py --pcs 1000 --seed 42 \
  --format json --output dist/simulation.json
```

Perfis: `bom` (55%), `medio` (25%), `baixo` (15%) e `critico` (5%). A semente
torna o resultado reproduzível. Métricas medidas em
[`docs/FIELD_REPORT.md`](docs/FIELD_REPORT.md).

## Desenvolvimento

```bash
make venv        # cria .venv e instala tudo
make test        # pytest
make coverage    # cobertura (falha abaixo de 85%)
make lint        # ruff check + format --check
make security    # bandit + pip-audit
make build       # binário + tarball + sha256
make iso         # ISO via Docker
make sim         # simulação de 1000 PCs
```

Estado atual: **127 testes**, **94,2% de cobertura** de branches, `ruff`,
`mypy`, `bandit`, `pip-audit`, `shellcheck` e `terraform validate` limpos.

## Segurança

- Download e execução exigem SHA256; HTTP é recusado por padrão.
- SSH sem root, `BatchMode=yes`, host key configurável e limpeza remota.
- Nenhum `eval`/`source` de conteúdo baixado.
- Entradas validadas por regex; argumentos passados como arrays.
- Relate vulnerabilidades conforme [`SECURITY.md`](SECURITY.md).

## Limitações

- O binário publicado é Linux x86_64; não há build para ARM, Windows ou macOS.
- O modo bare-metal depende de `/proc`, `/sys` e, para alguns campos,
  `dmidecode` (root). Sem esses dados, o check correspondente falha de forma
  explícita em vez de inventar um valor.
- Em modo host, "disco" significa **espaço livre** no ponto de montagem; em
  bare-metal, é o **tamanho total** dos discos detectados.
- O ISO não configura PXE nem instala o SO: ele valida e entrega o relatório.
  O provisionamento real é responsabilidade da sua automação.
- A imagem do SystemRescue é fixada em 13.03; atualizar exige revisar o hash e
  revalidar o ISO.

## Estrutura

```text
validator/            motor de validação (models, rules, hardware, checks, engine, report, cli)
scripts/              bootstrap, remote_validate, build_release, build_iso, simulação
terraform/            módulo data.external + gate de instalação
packaging/            spec do PyInstaller, receita do SystemRescue, Dockerfile do ISO
tests/                unitários, CLI, bootstrap, scripts, packaging e Terraform
docs/                 arquitetura, operação, SRS e relatório de campo
```

## Documentação

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — módulos, fluxo e decisões.
- [`docs/OPERATIONS.md`](docs/OPERATIONS.md) — runbook de uso e troubleshooting.
- [`docs/FIELD_REPORT.md`](docs/FIELD_REPORT.md) — métricas reais e baseline 1.x vs 2.0.
- [`docs/SRS.md`](docs/SRS.md) — especificação de requisitos.
- [`SECURITY.md`](SECURITY.md) — política e modelo de ameaças.
- [`CHANGELOG.md`](CHANGELOG.md) — histórico.

## Licença

MIT — veja [`LICENSE`](LICENSE).

**Autor:** Reginaldo Marcilio · [@Regimarcilio](https://github.com/Regimarcilio)
