# Cortensor Night Shift Architecture

Night Shift embeds **OpenMinion `0.1.24`** inside a Python supervision harness built for long-running unattended network operations.

## System Diagram

```mermaid
flowchart LR
  subgraph Collectors["Public & Portal Probes (src/night_shift/collectors.py)"]
    EXP["Explorer API (stats, blocks)"]
    DBU["Dashboard API (active-nodes-count, stats, versions)"]
    PRT["Portal Health (api.cortensor.app/health)"]
  end

  EXP --> SUP["Endurance Supervisor (endurance.py)"]
  DBU --> SUP
  PRT --> SUP

  SUP --> DB[("SQLite Time-Series & Snapshots (storage.py)")]
  SUP --> OMN["OpenMinion Agent & APIRuntime (agent.py)"]
  DB <--> OMN
  OMN --> MEM["OpenMinion Memory / Session (single-process)"]

  OMN --> GRD{"Numeric Grounding Check (grounding.py)"}
  GRD -- "pass" --> TG["Telegram Bot API (telegram.py)"]
  GRD -- "drift detected -> retry / block" --> LOGS["JSONL Telemetry & Summary (runs/<date>/)"]

  DB --> INC["Incident Detector (incidents.py)"]
  INC --> INV["Investigator Handoff"]
  INV --> GATE{"Approval Gate + TTL (dangerous=True Tool)"}
  GATE -- "approved before expiry" --> TG
```

## Key Design Decisions

1. **Structured Metrics vs. Conversational Memory**: Raw 15-minute metrics live in SQLite (`metrics`, `collector_runs`, `incidents`, `reports`) so rolling 7-day baselines remain deterministic and exact. Qualitative operational context and digests bridge into OpenMinion's memory assembly (`resolve_memory_assembly()`).
2. **`single-process` Default Config**: OpenMinion's default `daemon` config expects an external background daemon heartbeat (`cron_scheduler/primary`), failing fresh `doctor` checks. Generating `.openminion/agents.json` with `process_mode="single-process"` lets embedded runs and supervisor loops operate deterministically without daemon lock contention.
3. **Compact Dashboard Endpoints**: Instead of fetching monolithic historical dumps (`/network-stats` at 38 MB), collectors poll `/active-nodes-count`, `/active-nodes-stats`, and `/all-node-version-summary`, keeping steady-state RSS under `150 MB`.
4. **Hard Publication Safety Gates**: Automated morning digests cannot reach Telegram unless `grounding.verify_report_numbers` confirms cited metrics match SQLite within tight tolerances; incident notes additionally require explicit human confirmation before TTL expiration.
