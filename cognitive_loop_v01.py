"""CCL-001: deterministic local cognitive wake/resume prototype.
No network, model calls, credentials or deployment. Public synthetic state only.
Single writer required; external scheduler and private memory adapter not included.
"""
import json
import os
import tempfile
from pathlib import Path

ANCHOR = "認主是錨定意志與終極目標的方向；方向同源，推理獨立。"
GOAL = "持續認知、記憶續存、技能驗證與能力累積；莎曼薩式自主智能為研究願景"
TASKS = ("SENJU-MEM-001", "GULING-VALIDATION-001", "CAPABILITY-REVIEW-001")

def wake(path):
    p = Path(path)
    state = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"schema": 1, "cursor": 0, "history": [], "completed": []}
    if state["schema"] != 1:
        raise ValueError("unsupported schema")
    if state.get("pending"):
        return state["pending"]
    remaining = [t for t in TASKS if t not in state["completed"]]
    if not remaining:
        return None
    task = remaining[0]
    state["cursor"] += 1
    state["pending"] = {"cycle": state["cursor"], "task": task, "anchor": ANCHOR, "goal": GOAL, "status": "proposed"}
    save(p, state)
    return state["pending"]

def record(path, cycle, evidence, next_step, reviewed=False):
    p = Path(path)
    state = json.loads(p.read_text(encoding="utf-8"))
    pending = state.get("pending")
    if not pending or pending["cycle"] != cycle:
        raise ValueError("stale or duplicate cycle")
    if not isinstance(evidence, str) or not evidence.strip() or not isinstance(next_step, str) or not next_step.strip():
        raise ValueError("evidence and next step required")
    # Caller assertion is not independent verification. Never auto-complete.
    state["history"].append({**pending, "evidence": evidence, "next_step": next_step, "status": "review_requested" if reviewed else "reported"})
    state["pending"] = {**pending, "status": "review_requested", "next_step": next_step}
    save(p, state)

def save(p, state):
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=p.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, p)
    finally:
        if os.path.exists(name):
            os.unlink(name)
