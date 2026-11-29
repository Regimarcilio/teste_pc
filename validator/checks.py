"""Concrete checks for host and bare-metal modes."""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .hardware import HardwareSpec
from .models import CheckResult
from .rules import Requirements

_OS_RELEASE = Path("/etc/os-release")


def _read_os_release(path: Path | None = None) -> dict[str, str]:
    data: dict[str, str] = {}
    path = path or _OS_RELEASE
    try:
        content = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return data
    for line in content.splitlines():
        if "=" not in line or line.startswith("#"):
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip().strip('"').strip("'")
    return data


def _command_version(candidates: list[str]) -> tuple[str | None, str | None]:
    """Return (executable, version string) for the first candidate found."""

    for name in candidates:
        path = shutil.which(name)
        if not path:
            continue
        try:
            result = subprocess.run(
                [path, "--version"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if result.returncode == 0:
            first_line = (result.stdout or result.stderr).strip().splitlines()
            return path, first_line[0] if first_line else "unknown"
    return None, None


class HostChecker:
    """Checks a machine that already has an operating system."""

    def __init__(
        self,
        requirements: Requirements,
        *,
        path: Path = Path("/"),
        skip_optional: bool = False,
        hardware: HardwareSpec | None = None,
    ) -> None:
        self.requirements = requirements
        self.path = path
        self.skip_optional = skip_optional
        self.hardware = hardware

    def collect(self) -> dict[str, CheckResult]:
        checks: dict[str, CheckResult] = {
            "ram": self.check_ram(),
            "disk": self.check_disk(),
            "os": self.check_os(),
            "python": self.check_python(),
            "cpu": self.check_cpu(),
            "architecture": self.check_architecture(),
            "uefi": self.check_uefi(),
        }
        if not self.skip_optional:
            checks["mysql"] = self.check_mysql()
            checks["vscode"] = self.check_vscode()
            checks["browser"] = self.check_browser()
        return checks

    def check_ram(self) -> CheckResult:
        min_ram = self.requirements.min_ram_gb
        ram_gb = 0.0
        try:
            import psutil  # type: ignore[import-not-found]

            ram_gb = round(psutil.virtual_memory().total / 1024**3, 2)
        except Exception:  # pragma: no cover - psutil is a hard dependency
            meminfo = Path("/proc/meminfo")
            try:
                for line in meminfo.read_text(encoding="utf-8").splitlines():
                    if line.startswith("MemTotal:"):
                        ram_gb = round(int(line.split()[1]) / 1024**2, 2)
                        break
            except (OSError, IndexError, ValueError):
                pass

        passed = ram_gb >= min_ram
        if ram_gb <= 0:
            message = "[ERRO] RAM: não foi possível detectar a memória instalada."
            recommendation = (
                "Verifique se /proc/meminfo está disponível ou execute com "
                "permissão para usar dmidecode."
            )
        elif passed:
            message = f"[OK] RAM: {ram_gb} GB (mínimo: {min_ram} GB)"
            recommendation = None
        else:
            message = f"[ERRO] RAM: {ram_gb} GB (mínimo: {min_ram} GB) - insuficiente."
            recommendation = f"Aumentar a RAM para pelo menos {min_ram} GB (atual: {ram_gb} GB)."

        return CheckResult(
            key="ram",
            name="RAM",
            passed=passed,
            value=ram_gb,
            required=f">= {min_ram} GB",
            message=message,
            severity="critical",
            recommendation=recommendation,
        )

    def check_disk(self) -> CheckResult:
        min_disk = self.requirements.min_disk_gb
        try:
            usage = shutil.disk_usage(self.path)
            free_gb = round(usage.free / 1024**3, 2)
            total_gb = round(usage.total / 1024**3, 2)
        except OSError as exc:
            return CheckResult(
                key="disk",
                name="Disco",
                passed=False,
                value="unknown",
                required=f">= {min_disk} GB livres em {self.path}",
                message=f"[ERRO] Disco: não foi possível medir {self.path}: {exc}",
                severity="critical",
                recommendation="Verifique o ponto de montagem informado em --path.",
            )

        passed = free_gb >= min_disk
        if passed:
            message = (
                f"[OK] Disco: {free_gb} GB livres de {total_gb} GB em {self.path} "
                f"(mínimo: {min_disk} GB)"
            )
            recommendation = None
        else:
            message = (
                f"[ERRO] Disco: {free_gb} GB livres de {total_gb} GB em {self.path} "
                f"(mínimo: {min_disk} GB) - espaço insuficiente."
            )
            recommendation = (
                f"Liberar pelo menos {min_disk} GB livres em {self.path} (atual: {free_gb} GB)."
            )

        return CheckResult(
            key="disk",
            name="Disco",
            passed=passed,
            value=f"{free_gb} GB livres de {total_gb} GB",
            required=f">= {min_disk} GB livres",
            message=message,
            severity="critical",
            recommendation=recommendation,
        )

    def check_os(self) -> CheckResult:
        system = platform.system()
        release = platform.release()
        required = "Windows 10+ / macOS 11+ / Ubuntu 20.04+ / Debian 11+"

        if system == "Linux":
            data = _read_os_release()
            distro = data.get("ID", "").lower()
            version_id = data.get("VERSION_ID", "")
            pretty = data.get("PRETTY_NAME") or f"Linux {release}"
            if distro == "ubuntu":
                match = re.match(r"(\d+)\.(\d+)", version_id)
                if match and (int(match.group(1)), int(match.group(2))) < (20, 4):
                    return self._os_failure(
                        pretty, required, "Ubuntu 20.04 ou superior é obrigatório."
                    )
                return self._os_success(pretty, required)
            if distro in {"debian", "raspbian"}:
                match = re.match(r"(\d+)", version_id)
                if match and int(match.group(1)) < 11:
                    return self._os_failure(
                        pretty, required, "Debian 11 ou superior é obrigatório."
                    )
                return self._os_success(pretty, required)
            kernel_match = re.match(r"(\d+)\.(\d+)", release)
            if kernel_match and int(kernel_match.group(1)) < 5:
                return self._os_failure(
                    pretty,
                    required,
                    f"Kernel {release} é antigo; recomenda-se Linux 5.4+.",
                )
            return self._os_success(pretty, required)

        if system == "Windows":
            version = platform.version()
            parts = version.split(".")
            try:
                major = int(parts[0])
                build = int(parts[2]) if len(parts) > 2 else 0
            except (IndexError, ValueError):
                return self._os_failure(
                    f"Windows {release}", required, "Versão do Windows não reconhecida."
                )
            if major < 10 or (major == 10 and build < 10240):
                return self._os_failure(
                    f"Windows {release} (build {build})",
                    required,
                    "Windows 10 (build 10240) ou superior é obrigatório.",
                )
            return self._os_success(f"Windows {release} (build {build})", required)

        if system == "Darwin":
            mac_version = platform.mac_ver()[0] or release
            match = re.match(r"(\d+)", mac_version)
            if match and int(match.group(1)) < 11:
                return self._os_failure(
                    f"macOS {mac_version}", required, "macOS 11 ou superior é obrigatório."
                )
            return self._os_success(f"macOS {mac_version}", required)

        return self._os_failure(
            system or "desconhecido", required, "Sistema operacional não suportado."
        )

    def _os_success(self, value: str, required: str) -> CheckResult:
        return CheckResult(
            key="os",
            name="Sistema Operacional",
            passed=True,
            value=value,
            required=required,
            message=f"[OK] SO: {value}",
            severity="critical",
        )

    def _os_failure(self, value: str, required: str, detail: str) -> CheckResult:
        return CheckResult(
            key="os",
            name="Sistema Operacional",
            passed=False,
            value=value,
            required=required,
            message=f"[ERRO] SO: {value} - {detail}",
            severity="critical",
            recommendation="Atualizar o sistema operacional para uma versão suportada.",
        )

    def check_python(self) -> CheckResult:
        current = sys.version_info[:2]
        required = self.requirements.min_python
        passed = current >= required
        version = f"{current[0]}.{current[1]}"
        required_text = f"{required[0]}.{required[1]}"
        if passed:
            message = f"[OK] Python: {version} (mínimo: {required_text})"
            recommendation = None
        else:
            message = f"[ERRO] Python: {version} (mínimo: {required_text}) - desatualizado."
            recommendation = f"Atualizar o Python para {required_text}+."
        return CheckResult(
            key="python",
            name="Python",
            passed=passed,
            value=version,
            required=f">= {required_text}",
            message=message,
            severity="critical",
            recommendation=recommendation,
        )

    def check_cpu(self) -> CheckResult:
        min_cores = self.requirements.min_cpu_cores
        physical = 0
        logical = os.cpu_count() or 0
        try:
            import psutil  # type: ignore[import-not-found]

            physical = psutil.cpu_count(logical=False) or 0
            logical = psutil.cpu_count(logical=True) or logical
        except Exception:  # pragma: no cover - psutil is a hard dependency
            physical = logical
        passed = physical >= min_cores
        value = f"{physical} físicos / {logical} lógicos"
        if passed:
            message = f"[OK] CPU: {value} (mínimo: {min_cores} núcleos físicos)"
            recommendation = None
        else:
            message = f"[ATENÇÃO] CPU: {value} (recomendado: {min_cores}+ núcleos físicos)"
            recommendation = f"Considerar CPU com {min_cores}+ núcleos físicos."
        return CheckResult(
            key="cpu",
            name="CPU",
            passed=passed,
            value=value,
            required=f">= {min_cores} núcleos físicos",
            message=message,
            severity="warning",
            recommendation=recommendation,
        )

    def check_architecture(self) -> CheckResult:
        arch = platform.machine()
        is_64bit = arch in {"x86_64", "AMD64", "aarch64", "arm64"} or "64" in arch.lower()
        if is_64bit:
            message = f"[OK] Arquitetura: {arch} (64-bit)"
            recommendation = None
        else:
            message = f"[ATENÇÃO] Arquitetura: {arch} (32-bit detectado; usar 64-bit)"
            recommendation = "Usar uma instalação de 64 bits."
        return CheckResult(
            key="architecture",
            name="Arquitetura",
            passed=is_64bit,
            value=arch,
            required="64-bit",
            message=message,
            severity="warning",
            recommendation=recommendation,
        )

    def check_uefi(self) -> CheckResult:
        if self.hardware is not None:
            uefi = self.hardware.uefi
        else:
            uefi = Path("/sys/firmware/efi").is_dir()
        message = (
            "[INFO] Firmware: UEFI detectado"
            if uefi
            else "[INFO] Firmware: BIOS/legacy detectado (UEFI é recomendado, não obrigatório)"
        )
        return CheckResult(
            key="uefi",
            name="Firmware",
            passed=uefi,
            value="UEFI" if uefi else "BIOS/legacy",
            required="recomendado",
            message=message,
            severity="info",
            advisory=True,
        )

    def check_mysql(self) -> CheckResult:
        path, version = _command_version(["mysql", "mariadb", "mysqld"])
        if path:
            return CheckResult(
                key="mysql",
                name="MySQL/MariaDB",
                passed=True,
                value=version,
                required="opcional",
                message=f"[OK] MySQL/MariaDB: {version}",
                severity="info",
            )
        return CheckResult(
            key="mysql",
            name="MySQL/MariaDB",
            passed=False,
            value="não instalado",
            required="opcional",
            message="[INFO] MySQL/MariaDB: não detectado (opcional para desenvolvimento)",
            severity="info",
        )

    def check_vscode(self) -> CheckResult:
        path, version = _command_version(["code", "codium"])
        if path:
            return CheckResult(
                key="vscode",
                name="VS Code",
                passed=True,
                value=version,
                required="opcional",
                message=f"[OK] VS Code: {version}",
                severity="info",
            )
        return CheckResult(
            key="vscode",
            name="VS Code",
            passed=False,
            value="não instalado",
            required="opcional",
            message="[INFO] VS Code: não detectado (opcional para desenvolvimento)",
            severity="info",
        )

    def check_browser(self) -> CheckResult:
        path, version = _command_version(
            [
                "google-chrome",
                "chromium",
                "chromium-browser",
                "firefox",
                "microsoft-edge",
            ]
        )
        if path:
            return CheckResult(
                key="browser",
                name="Navegador",
                passed=True,
                value=version,
                required="opcional",
                message=f"[OK] Navegador: {version}",
                severity="info",
            )
        return CheckResult(
            key="browser",
            name="Navegador",
            passed=False,
            value="não detectado",
            required="opcional",
            message="[INFO] Navegador: não detectado (opcional)",
            severity="info",
        )


class BaremetalChecker:
    """Maps a :class:`HardwareSpec` to checks without an installed OS."""

    def __init__(self, requirements: Requirements, hardware: HardwareSpec) -> None:
        self.requirements = requirements
        self.hardware = hardware

    def collect(self) -> dict[str, CheckResult]:
        spec = self.hardware
        min_ram = self.requirements.min_ram_gb
        min_disk = self.requirements.min_disk_gb
        min_cpu = self.requirements.min_cpu_cores

        if spec.ram_gb <= 0:
            ram_passed = False
            ram_message = "[ERRO] RAM: não foi possível detectar a memória instalada."
            ram_recommendation = (
                "Verificar se o kernel expõe /proc/meminfo ou executar com dmidecode "
                "disponível e permissão de root."
            )
        else:
            ram_passed = spec.ram_gb >= min_ram
            if ram_passed:
                ram_message = f"[OK] RAM: {spec.ram_gb} GB (mínimo: {min_ram} GB)"
                ram_recommendation = None
            else:
                ram_message = f"[ERRO] RAM: {spec.ram_gb} GB (mínimo: {min_ram} GB) - insuficiente."
                ram_recommendation = (
                    f"Aumentar a RAM para pelo menos {min_ram} GB (atual: {spec.ram_gb} GB)."
                )

        if spec.disk_gb <= 0:
            disk_passed = False
            disk_message = "[ERRO] Disco: nenhum disco de armazenamento foi detectado."
            disk_recommendation = (
                "Verificar drivers de armazenamento (NVMe/AHCI/virtio) e se /sys/block "
                "lista o disco alvo."
            )
        else:
            disk_passed = spec.disk_gb >= min_disk
            if disk_passed:
                disk_message = (
                    f"[OK] Disco: {spec.disk_gb} GB totais em {len(spec.disks)} dispositivo(s) "
                    f"(mínimo: {min_disk} GB)"
                )
                disk_recommendation = None
            else:
                disk_message = (
                    f"[ERRO] Disco: {spec.disk_gb} GB totais (mínimo: {min_disk} GB) - "
                    "capacidade insuficiente."
                )
                disk_recommendation = (
                    f"Usar disco com pelo menos {min_disk} GB (atual: {spec.disk_gb} GB)."
                )

        cpu_passed = spec.cpu_cores >= min_cpu
        cpu_message = (
            f"[OK] CPU: {spec.cpu_cores} núcleos físicos / {spec.cpu_logical} lógicos "
            f"(mínimo: {min_cpu})"
            if cpu_passed
            else f"[ATENÇÃO] CPU: {spec.cpu_cores} núcleos físicos (recomendado: {min_cpu}+)"
        )

        arch = spec.architecture
        arch_passed = arch in {"x86_64", "AMD64", "aarch64", "arm64"} or "64" in arch.lower()

        return {
            "ram": CheckResult(
                key="ram",
                name="RAM",
                passed=ram_passed,
                value=spec.ram_gb,
                required=f">= {min_ram} GB",
                message=ram_message,
                severity="critical",
                recommendation=ram_recommendation,
            ),
            "disk": CheckResult(
                key="disk",
                name="Disco",
                passed=disk_passed,
                value=spec.disk_gb,
                required=f">= {min_disk} GB",
                message=disk_message,
                severity="critical",
                recommendation=disk_recommendation,
            ),
            "cpu": CheckResult(
                key="cpu",
                name="CPU",
                passed=cpu_passed,
                value=f"{spec.cpu_cores} físicos / {spec.cpu_logical} lógicos",
                required=f">= {min_cpu} núcleos físicos",
                message=cpu_message,
                severity="warning",
                recommendation=(
                    None if cpu_passed else f"Considerar CPU com {min_cpu}+ núcleos físicos."
                ),
            ),
            "architecture": CheckResult(
                key="architecture",
                name="Arquitetura",
                passed=arch_passed,
                value=arch,
                required="64-bit",
                message=(
                    f"[OK] Arquitetura: {arch} (64-bit)"
                    if arch_passed
                    else f"[ATENÇÃO] Arquitetura: {arch} (32-bit detectado; usar 64-bit)"
                ),
                severity="warning",
                recommendation=None if arch_passed else "Usar uma instalação de 64 bits.",
            ),
            "disk_type": CheckResult(
                key="disk_type",
                name="Tipo de disco",
                passed=spec.disk_type in {"SSD", "HDD"},
                value=spec.disk_type,
                required="SSD ou HDD",
                message=(
                    f"[INFO] Disco: {spec.disk_type} "
                    f"({', '.join(disk.device for disk in spec.disks) or 'nenhum'})"
                ),
                severity="info",
                advisory=True,
            ),
            "uefi": CheckResult(
                key="uefi",
                name="Firmware",
                passed=spec.uefi,
                value="UEFI" if spec.uefi else "BIOS/legacy",
                required="recomendado",
                message=(
                    "[INFO] Firmware: UEFI detectado"
                    if spec.uefi
                    else "[INFO] Firmware: BIOS/legacy detectado (UEFI é recomendado, "
                    "não obrigatório)"
                ),
                severity="info",
                advisory=True,
            ),
        }
