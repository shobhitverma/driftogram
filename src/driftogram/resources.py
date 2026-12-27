"""Look at the machine and choose how hard to work.

Driftogram checks free memory and processor cores when it starts and picks a tier. A tier
changes batch sizes, thread counts and how many items topics are fitted on. It never changes
the embedding model: vectors from different models cannot be mixed, so a model that depended
on the tier would mean re-embedding the whole history whenever the machine was busy.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass

MB = 1024 * 1024


@dataclass(frozen=True)
class Machine:
    cores: int
    total_mb: int
    available_mb: int


@dataclass(frozen=True)
class Tier:
    name: str
    embed_batch: int
    embed_threads: int  # 0 lets the runtime use every core
    fit_sample: int
    chunk: int
    compiler_threads: int  # 0 leaves the default
    polite: bool  # lower this process's scheduling priority

    def describe(self, machine: Machine) -> str:
        return (f"{self.name} tier ({machine.cores} cores, {machine.available_mb / 1024:.1f} GB of "
                f"{machine.total_mb / 1024:.0f} GB free)")


def _total_mb() -> int:
    try:
        if sys.platform == "win32":
            return _windows_memory()[0]
        return int(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / MB)
    except (ValueError, OSError, AttributeError):
        return 0


def _windows_memory() -> tuple[int, int]:
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]

    status = Status()
    status.dwLength = ctypes.sizeof(Status)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))  # type: ignore[attr-defined]
    return int(status.ullTotalPhys / MB), int(status.ullAvailPhys / MB)


def parse_meminfo(text: str) -> int:
    """Available memory in MB from Linux's /proc/meminfo."""
    found = re.search(r"^MemAvailable:\s+(\d+)\s*kB", text, re.MULTILINE)
    if found:
        return int(found.group(1)) // 1024
    parts = {k: int(v) for k, v in re.findall(r"^(MemFree|Buffers|Cached):\s+(\d+)\s*kB", text, re.MULTILINE)}
    return sum(parts.values()) // 1024


def parse_vm_stat(text: str) -> int:
    """Available memory in MB from macOS's vm_stat: free, inactive, speculative and purgeable pages."""
    size = re.search(r"page size of (\d+) bytes", text)
    page = int(size.group(1)) if size else 4096
    pages = 0
    for name in ("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"):
        found = re.search(rf"^{name}:\s+(\d+)", text, re.MULTILINE)
        pages += int(found.group(1)) if found else 0
    return pages * page // MB


def _available_mb(total: int) -> int:
    try:
        if sys.platform.startswith("linux"):
            with open("/proc/meminfo", encoding="utf-8") as handle:
                return parse_meminfo(handle.read())
        if sys.platform == "darwin":
            out = subprocess.run(["/usr/bin/vm_stat"], capture_output=True, text=True, timeout=5, check=False).stdout
            value = parse_vm_stat(out)
            if value:
                return value
        if sys.platform == "win32":
            return _windows_memory()[1]
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        pass
    return total // 2  # cannot tell: assume half is free


def machine() -> Machine:
    total = _total_mb()
    cores = os.cpu_count() or 1
    try:  # respect a container or task-set limit where the platform reports one
        cores = min(cores, len(os.sched_getaffinity(0)))  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        pass
    return Machine(cores, total, min(_available_mb(total), total) if total else _available_mb(total))


def tier_named(name: str, cores: int) -> Tier:
    if name == "low":
        return Tier("low", 4, min(4, max(1, cores // 2)), 2000, 500, 1, True)
    if name == "high":
        return Tier("high", 32, 0, 10000, 5000, 0, False)
    return Tier("standard", 16, max(2, cores // 2), 5000, 2000, max(2, cores // 2), False)


def choose(m: Machine) -> Tier:
    """Low when memory or cores are scarce, high when both are plentiful, standard otherwise."""
    if m.cores <= 2 or (m.available_mb and m.available_mb < 1500):
        return tier_named("low", m.cores)
    if m.cores >= 8 and m.available_mb >= 6000:
        return tier_named("high", m.cores)
    return tier_named("standard", m.cores)


def resolve(requested: str | None) -> tuple[Tier, Machine]:
    """The tier to use: the one asked for (flag or DRIFTOGRAM_TIER), or chosen from the machine."""
    m = machine()
    asked = (requested or "auto").lower()
    name = asked if asked != "auto" else (os.environ.get("DRIFTOGRAM_TIER") or "auto").lower()
    if name in ("low", "standard", "high"):
        return tier_named(name, m.cores), m
    return choose(m), m


def worker_environment(tier: Tier) -> dict[str, str]:
    """Environment for a worker process: thread limits must be set before its libraries load."""
    env = dict(os.environ)
    if tier.compiler_threads:
        env.setdefault("NUMBA_NUM_THREADS", str(tier.compiler_threads))
        env.setdefault("OMP_NUM_THREADS", str(tier.compiler_threads))
    return env


def apply(tier: Tier) -> None:
    """Make this process work at the given tier."""
    import dataclasses

    from . import config, embed, pipeline

    pipeline.LIMITS = dataclasses.replace(config.LIMITS, fit_sample=tier.fit_sample, chunk=tier.chunk)
    embed.BATCH, embed.THREADS = tier.embed_batch, tier.embed_threads
    if tier.polite and hasattr(os, "nice"):
        try:
            os.nice(10)
        except OSError:
            pass
