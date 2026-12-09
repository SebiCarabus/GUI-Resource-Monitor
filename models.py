from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class ResourceSnapshot:
    """
    One reading of the system resources at a given moment.
    slots=True -> no per-instance __dict__, so thousands of snapshots use less memory.
    """
    timestamp: datetime
    cpu_percent: float
    memory_percent: float
    memory_used_gb: float
    disk_percent: float
    net_sent_kbps: float
    net_recv_kbps: float


# Backwards compatible alias (old, misspelled name used in earlier phases)
RecourceSnapshot = ResourceSnapshot
