from dataclasses import dataclass
from datetime import datetime

@dataclass(frozen=True)
class RecourceSnapshot:
    timestamp: datetime
    cpu_percent: float
    memory_percent: float
    memory_used_gb: float
    disk_percent: float
    net_sent_kbps: float
    net_recv_kbps: float
