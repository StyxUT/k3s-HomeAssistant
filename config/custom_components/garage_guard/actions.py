"""Cycle-bound per-recipient capability tokens, independent of iOS device_id."""
import hashlib
import hmac


def action_id(door, cycle, nonce, verb, device):
    message = f"{door}:{cycle}:{verb}:{device}"
    signature = hmac.new(nonce.encode(), message.encode(), hashlib.sha256).hexdigest()
    return f"GG2:{door}:{cycle}:{verb}:{device}:{signature}"


def resolve_action(identifier, records, residents):
    parts = identifier.split(":")
    if len(parts) != 6 or parts[0] != "GG2":
        return None
    _, door, cycle_id, verb, device, signature = parts
    if door not in records or device not in residents or verb not in ("close", "cancel"):
        return None
    cycle = records[door].get("cycle")
    if not cycle or cycle["id"] != cycle_id or not cycle.get("action_nonce"):
        return None
    expected = action_id(door, cycle_id, cycle["action_nonce"], verb, device).split(":")[-1]
    if not hmac.compare_digest(signature, expected):
        return None
    return door, cycle_id, cycle["action_nonce"], verb, device
