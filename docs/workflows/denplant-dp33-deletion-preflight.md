# DP-33-FIX.3 — protected patient deletion preflight

Cumulative draft against main, based on FIX.2 (PR #32) and FIX.1 (PR #31).
FIX.1 CI verified; no run for FIX.2 SHA was visible because CI filters PR base
branches. This cumulative PR targets main to validate all changes together.

Before audit insertion or cleanup, lock the patient and publish a transactional
preflight to module-owned handlers. NTS records in every state, prescriptions
in every state and appointment professional history block deletion with 409.
Existing fiscal checks remain. Appointment history retains RESTRICT; the
ORM mapping mirrors ag_0008. No migration or trigger changes in FIX.3.
The frontend displays the standard message for 409, not internal errors.

No purge of NTS drafts is authorized: the existing clinical retention contract
prohibits physical deletion. A separate approved retention design is needed.
Clinical archived read access, icon routing, physical schema parity, staging
rehearsal, backups and deployment remain separate gates. No production changes.
