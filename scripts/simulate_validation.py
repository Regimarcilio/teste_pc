#!/usr/bin/env python3
"""Deterministic mass-validation simulation.

Uses the real engine (`run_validation` with an injected HardwareSpec) so the
simulation exercises the same approval rules as production.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from validator.engine import run_validation  # noqa: E402
from validator.hardware import DiskInfo, HardwareSpec  # noqa: E402
from validator.rules import Requirements  # noqa: E402

PROFILES = {
    "bom": {
        "weight": 0.55,
        "ram_gb": 16.0,
        "cpu_cores": 8,
        "disk_gb": 512.0,
        "disk_type": "SSD",
        "uefi": True,
    },
    "medio": {
        "weight": 0.25,
        "ram_gb": 8.0,
        "cpu_cores": 4,
        "disk_gb": 256.0,
        "disk_type": "SSD",
        "uefi": True,
    },
    "baixo": {
        "weight": 0.15,
        "ram_gb": 4.0,
        "cpu_cores": 2,
        "disk_gb": 128.0,
        "disk_type": "HDD",
        "uefi": False,
    },
    "critico": {
        "weight": 0.05,
        "ram_gb": 2.0,
        "cpu_cores": 1,
        "disk_gb": 32.0,
        "disk_type": "HDD",
        "uefi": False,
    },
}


@dataclass
class SimulatedPC:
    pc_id: str
    profile: str
    hardware: HardwareSpec


def build_spec(profile: str, pc_id: str) -> HardwareSpec:
    data = PROFILES[profile]
    disk = DiskInfo(
        device=f"sim{pc_id}",
        size_gb=float(data["disk_gb"]),
        rotational=data["disk_type"] == "HDD",
        model=f"Simulated {data['disk_type']}",
    )
    return HardwareSpec(
        ram_gb=float(data["ram_gb"]),
        ram_source="simulation",
        cpu_cores=int(data["cpu_cores"]),
        cpu_logical=int(data["cpu_cores"]) * 2,
        cpu_model=f"Simulated CPU ({profile})",
        disk_gb=float(data["disk_gb"]),
        disk_type=str(data["disk_type"]),
        disks=[disk],
        architecture="x86_64",
        bios_vendor="Simulated",
        bios_version="1.0",
        uefi=bool(data["uefi"]),
    )


def generate(count: int, seed: int) -> list[SimulatedPC]:
    # Determinístico e não usado para segurança (B311 é intencional).
    rng = random.Random(seed)  # noqa: S311  # nosec B311
    names = list(PROFILES)
    weights = [PROFILES[name]["weight"] for name in names]
    pcs: list[SimulatedPC] = []
    for index in range(1, count + 1):
        profile = rng.choices(names, weights=weights, k=1)[0]
        pc_id = f"pc-{index:04d}"
        pcs.append(SimulatedPC(pc_id, profile, build_spec(profile, pc_id)))
    return pcs


def run(count: int, seed: int) -> dict:
    requirements = Requirements()
    started = time.perf_counter()
    results = []
    for pc in generate(count, seed):
        report = run_validation(
            mode="baremetal",
            requirements=requirements,
            hardware=pc.hardware,
        )
        results.append(
            {
                "id": pc.pc_id,
                "profile": pc.profile,
                "valid": report.valid,
                "status": report.status,
                "score": report.score,
                "failed_checks": report.failed_checks,
                "ram_gb": pc.hardware.ram_gb,
                "cpu_cores": pc.hardware.cpu_cores,
                "disk_gb": pc.hardware.disk_gb,
                "uefi": pc.hardware.uefi,
            }
        )
    duration_ms = round((time.perf_counter() - started) * 1000, 2)
    approved = sum(1 for result in results if result["valid"])
    rejected = len(results) - approved
    return {
        "schema_version": "2.0",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": seed,
        "total": len(results),
        "approved": approved,
        "rejected": rejected,
        "approval_rate": round(approved / len(results) * 100, 1) if results else 0.0,
        "majority_approved": approved > len(results) / 2,
        "duration_ms": duration_ms,
        "pcs": results,
    }


def print_summary(data: dict) -> None:
    print(f"Simulação: {data['total']} PCs (seed={data['seed']})")
    print(
        f"Aprovados: {data['approved']} | Reprovados: {data['rejected']} "
        f"| Taxa: {data['approval_rate']}%"
    )
    print(f"Maioria aprovada: {'SIM' if data['majority_approved'] else 'NÃO'}")
    print(f"Duração: {data['duration_ms']} ms")
    print("-" * 64)
    for pc in data["pcs"]:
        mark = "OK " if pc["valid"] else "ERRO"
        failed = ",".join(pc["failed_checks"]) or "-"
        print(
            f"{mark} {pc['id']} {pc['profile']:<8} score={pc['score']:>5} "
            f"ram={pc['ram_gb']:>5}GB cpu={pc['cpu_cores']} disk={pc['disk_gb']:>6}GB "
            f"falhas={failed}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Simulação determinística de validação em massa")
    parser.add_argument("--pcs", type=int, default=20, help="Quantidade de PCs (padrão: 20)")
    parser.add_argument("--seed", type=int, default=42, help="Semente aleatória (padrão: 42)")
    parser.add_argument("--format", choices=["summary", "json"], default="summary")
    parser.add_argument("--output", type=Path, default=None, help="Salva o JSON neste caminho")
    args = parser.parse_args(argv)

    if args.pcs < 1:
        parser.error("--pcs deve ser >= 1")

    data = run(args.pcs, args.seed)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    if args.format == "json":
        print(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        print_summary(data)
        if args.output:
            print(f"JSON salvo em: {args.output}")
    return 0 if data["majority_approved"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
