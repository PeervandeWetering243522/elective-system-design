---
title: Architecture Decisions
nav_order: 2
has_children: true
permalink: /adr/
---

# Architecture Decision Records

Each record follows Nygard's format — **Context → Decision → Consequences** — plus the
alternatives that were rejected. Records are never edited to rewrite history; a later decision
*extends* or *supersedes* an earlier one and says so explicitly.

| ADR | Title | Status |
|---|---|---|
| [ADR-001](001-data-storage.html) | Initial data storage strategy | Accepted |
| [ADR-002](002-messaging.html) | Messaging architecture | Accepted — queue disabled in deployment by ADR-004 |
| [ADR-003](003-resilience.html) | Resilience strategy (SLO + DR tier) | Accepted |
| [ADR-004](004-compute.html) | Compute strategy | Accepted — extended by ADR-005 |
| [ADR-005](005-compute-deployment.html) | Compute & deployment strategy | Accepted (extends ADR-004) |
| [ADR-006](006-ml-serving.html) | ML serving architecture | Accepted |
