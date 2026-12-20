"""Stage C prerequisites for the Ralph loop.

Stdlib-only modules that land the two G-B conditions that must be in place
before production cycles:

* ``spend_meter``      -- C2: live per-cycle spend metering + halt threshold.
* ``triage_attestation`` -- C3: F-B9-1 ``attests-existing`` triage disposition.

Neither module is wired into the live Ralph runtime by this package: the
runtime lives on a remote VM (``~/workspace/ralph``). The handoff document
``docs/plans/2026-12-11-ralph-stage-c-prereqs-handoff.md`` records the intended
drop-in wiring and the open owner decisions.
"""

__all__ = ["spend_meter", "triage_attestation"]
