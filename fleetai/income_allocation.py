"""Explicit, auditable income allocation using existing operation metadata.

The full receipt remains in Income and in investor-facing reports.
Only an agreed owner allocation is excluded from the split base.
"""
import base64
import re

MARK = re.compile(r"\s*\[OWNER_INCOME:([A-Za-z0-9_=-]+)\]")

def allocation(raw):
    match = MARK.search(raw or "")
    if not match:
        return "shared", ""
    try:
        reason = base64.urlsafe_b64decode(match.group(1)).decode("utf-8")
    except (ValueError, UnicodeError):
        return "shared", ""
    return ("owner", reason) if reason.strip() else ("shared", "")

def tagged(raw, mode, reason=""):
    raw = MARK.sub("", raw or "").strip()
    if mode == "shared":
        return raw
    if mode != "owner" or not str(reason or "").strip():
        raise ValueError("Укажите основание согласованного личного дохода")
    reason = str(reason).strip()[:300]
    token = base64.urlsafe_b64encode(reason.encode("utf-8")).decode("ascii")
    return raw + " [OWNER_INCOME:" + token + "]"

def owner_operation_ids(session):
    from .models import Operation
    return {op.id for op in session.query(Operation).filter(Operation.type == "income").all()
            if allocation(op.raw_message)[0] == "owner"}
