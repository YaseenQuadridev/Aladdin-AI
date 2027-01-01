"""Shared runtime rules: one request at a time, one network exit, audit records.

Follows the OQ-013 design, sections 8, 10, 12 and 15. Nothing here verifies an
owner: ``StateGuard.owner_session`` stays ``None`` while OQ-013 is open.
"""

from aladdin.runtime.audit import AuditError, AuditWriter
from aladdin.runtime.folders import file_problem, folder_problem, protected_folder
from aladdin.runtime.outbound import ConsentRequired, ConsentStore, OutboundGate, Service
from aladdin.runtime.state import BusyError, RequestCancelled, StateGuard, Ticket

__all__ = [
    "AuditError",
    "AuditWriter",
    "BusyError",
    "ConsentRequired",
    "ConsentStore",
    "OutboundGate",
    "RequestCancelled",
    "Service",
    "StateGuard",
    "Ticket",
    "file_problem",
    "folder_problem",
    "protected_folder",
]
