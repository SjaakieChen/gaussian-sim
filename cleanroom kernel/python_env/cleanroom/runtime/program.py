"""Optional small helpers over the existing command/receipt contract.

No device calls, emulator dependencies, persistent Python stack, or new wire
fields. Every queue item and application variable is ordinary durable JSON.
"""
from __future__ import annotations

from standard_cleanroom_host import EntryDecision
from standard_cleanroom_protocol import normalize_command
from cleanroom.runtime.memory import memory_name
from pathlib import Path


def command(kind, **payload):
    return normalize_command({"kind": kind, "payload": payload}).as_dict()


def move(stage, target, *, speed=3000, intent="Program movement"):
    return command("move_stage", stage=stage, mode="absolute",
                   target_position_um=target, velocity_um_s=speed,
                   wait_timeout_ms=0, intent=intent)


def capture(label="frame"):
    return command("capture_frame", capture_id=label)


def choice(text, first="Continue", second="Cancel"):
    return command("choice", text=text, options=[first, second])


class Program:
    """A resumable program turn, with an optional serial command queue."""

    def __init__(self, context):
        self.context = context
        self.memory = context.domain_state
        self.phase = self.memory.get("phase", "start")
        receipt = context.observation
        if receipt and receipt.get("outcome") != "succeeded":
            raise ValueError(f"Action did not succeed: {receipt.get('outcome')}")
        self.result = dict((receipt or {}).get("result") or {})
        self._memory_writes = {}

    def shared(self, name, default=None):
        """Read a named project record available across separate program runs."""
        from copy import deepcopy
        name = memory_name(name)
        reads = self.memory.setdefault("_shared_reads", {})
        if name not in reads:
            reads[name] = deepcopy(self.context.shared_memory.get(name, {"revision": 0, "value": default}))
        return deepcopy(reads[name]["value"])

    def publish(self, name, value):
        """Commit with the next decision, rejecting a concurrent overwrite."""
        name = memory_name(name)
        self.shared(name)
        self._memory_writes[name] = {"expected_revision": self.memory["_shared_reads"][name]["revision"], "value": value}

    def _decision_state(self):
        if not self._memory_writes:
            return self.memory
        from copy import deepcopy
        state = deepcopy(self.memory)
        for name, write in self._memory_writes.items():
            state["_shared_reads"][name] = {
                "revision": write["expected_revision"] + 1,
                "value": deepcopy(write["value"]),
            }
        # Only the successful decision transaction stores this advanced cache.
        # A failed commit leaves the original context's observed revisions intact.
        return state

    def files(self, *parts):
        """Run-owned files without a machine drive letter or global log filename."""
        if not self.context.run_directory:
            raise ValueError("The host did not provide a run directory")
        root = Path(self.context.run_directory).resolve()
        path = root.joinpath(*parts).resolve()
        if path != root and root not in path.parents:
            raise ValueError("Program artifact path escapes its run directory")
        path.mkdir(parents=True, exist_ok=True)
        return path

    def send(self, action, next_phase, text=""):
        self.memory["phase"] = next_phase
        validated = normalize_command(action)
        return EntryDecision.command_next(validated.kind, validated.payload,
                                          domain_state=self._decision_state(), ui={"text": text}, memory_writes=self._memory_writes)

    def sequence(self, actions, next_phase, text=""):
        values = [normalize_command(a).as_dict() for a in actions]
        if not values:
            raise ValueError("A sequence needs at least one action")
        self.memory["_sequence"] = {"remaining": values[1:], "next": next_phase,
                                     "text": text}
        return self.send(values[0], "_sequence", text)

    def continue_sequence(self):
        if self.phase != "_sequence":
            return None
        queue = self.memory["_sequence"]
        if queue["remaining"]:
            action = queue["remaining"].pop(0)
            return self.send(action, "_sequence", queue["text"])
        self.phase = self.memory["phase"] = queue["next"]
        del self.memory["_sequence"]
        return None

    def done(self, **summary):
        return EntryDecision.done(summary, domain_state=self._decision_state(), memory_writes=self._memory_writes)

    def cancel(self, reason="Operator cancelled"):
        return EntryDecision.cancelled({"reason": reason}, domain_state=self.memory)
