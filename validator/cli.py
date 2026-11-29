"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .engine import run_validation
from .report import format_human, format_json, format_terraform_external, write_json
from .rules import Requirements
from .version import __version__


def build_parser(default_mode: str = "host") -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="validate-preinstall",
        description="Validador de pré-instalação: verifica se a máquina atende aos requisitos.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Exemplos:
  validate-preinstall                      # modo host (máquina com SO)
  validate-preinstall --mode baremetal     # execução em initramfs/USB
  validate-preinstall --json               # saída JSON para CI/CD
  validate-preinstall --format terraform-external
  validate-preinstall --save report.json --quiet
  validate-preinstall --min-ram 16 --min-disk 40 --min-cpu 4

Códigos de saída:
  0 = válido (todos os requisitos críticos atendidos)
  1 = inválido (algum requisito crítico não atendido)
  2 = válido com avisos (requisitos recomendados não atendidos)
""",
    )
    parser.add_argument(
        "--mode",
        choices=["auto", "host", "baremetal"],
        default=None,
        help=f"Modo de validação (padrão: {default_mode})",
    )
    parser.add_argument(
        "--format",
        choices=["human", "json", "terraform-external"],
        default=None,
        help="Formato da saída (padrão: human)",
    )
    parser.add_argument("--json", action="store_true", help="Atalho para --format json")
    parser.add_argument(
        "--save",
        nargs="?",
        const="validation_report.json",
        default=None,
        metavar="PATH",
        help="Salva o relatório JSON (padrão: validation_report.json)",
    )
    parser.add_argument("--min-ram", type=float, default=8.0, metavar="GB", help="RAM mínima em GB")
    parser.add_argument(
        "--min-disk", type=float, default=20.0, metavar="GB", help="Disco mínimo em GB"
    )
    parser.add_argument(
        "--min-cpu", type=int, default=2, metavar="N", help="Núcleos físicos mínimos"
    )
    parser.add_argument(
        "--path",
        type=Path,
        default=Path("/"),
        metavar="DIR",
        help="Ponto de montagem para medir espaço livre (modo host; padrão: /)",
    )
    parser.add_argument(
        "--disk-device",
        default=None,
        metavar="DEV",
        help="Disco alvo em modo bare-metal (ex.: /dev/nvme0n1)",
    )
    parser.add_argument(
        "--skip-optional",
        action="store_true",
        help="Pula verificações opcionais (MySQL, VS Code, navegador)",
    )
    parser.add_argument("--quiet", action="store_true", help="Não imprime a saída humana")
    parser.add_argument("--no-color", action="store_true", help="Desabilita cores ANSI")
    parser.add_argument("-v", "--verbose", action="store_true", help="Mostra valor e exigência")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _error_output(fmt: str, message: str) -> None:
    if fmt == "json":
        print(json.dumps({"status": "error", "error": message}, ensure_ascii=False))
    elif fmt == "terraform-external":
        print(
            json.dumps(
                {"valid": "false", "status": "error", "error": message},
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
    else:
        print(f"Erro: {message}", file=sys.stderr)


def main(argv: list[str] | None = None, default_mode: str = "host") -> int:
    parser = build_parser(default_mode)
    args = parser.parse_args(argv)

    fmt = args.format or ("json" if args.json else "human")
    requirements = Requirements(
        min_ram_gb=args.min_ram,
        min_disk_gb=args.min_disk,
        min_cpu_cores=args.min_cpu,
    )

    try:
        report = run_validation(
            mode=args.mode or default_mode,
            requirements=requirements,
            path=args.path,
            disk_device=args.disk_device,
            skip_optional=args.skip_optional,
        )
    except KeyboardInterrupt:
        print("Validação interrompida pelo usuário.", file=sys.stderr)
        return 130
    except Exception as exc:  # pragma: no cover - defensive boundary
        _error_output(fmt, str(exc))
        return 1

    if args.save:
        save_path = Path(args.save)
        try:
            write_json(report, save_path)
            if not args.quiet:
                print(f"Relatório salvo em: {save_path}", file=sys.stderr)
        except OSError as exc:
            print(f"Erro ao salvar relatório: {exc}", file=sys.stderr)
            return 1

    if fmt == "json":
        print(format_json(report))
    elif fmt == "terraform-external":
        print(format_terraform_external(report))
    elif not args.quiet:
        color = sys.stdout.isatty() and not args.no_color and os.environ.get("NO_COLOR") is None
        print(format_human(report, color=color, verbose=args.verbose))

    return report.exit_code
