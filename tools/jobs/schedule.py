# -*- coding: utf-8 -*-
"""Generate (but do not install) scheduler configuration from data/jobs/config.json.

All intervals come from config.json frequencies; nothing here is hard-coded in
multiple places. Running this module only writes example files under
data/jobs/schedule/ and never registers a Windows task or crontab entry.
"""
import argparse
import json
import os
import sys

from . import config

SCHED_DIR = os.path.join(config.DATA_DIR, "schedule")


def build_schedule(cfg=None):
    cfg = cfg or config.load_config()
    freq = cfg.get("frequencies") or {}
    discovery_h = int(freq.get("discovery_hours", 12))
    reverify_h = int(freq.get("reverify_hours", 12))
    quality_h = int(freq.get("full_quality_check_hours", 24))
    refresh_m = int(freq.get("frontend_refresh_minutes", 5))
    root = config.ROOT.replace("\\", "/")
    py = sys.executable.replace("\\", "/")
    cron = [
        "# CompactIndex jobs schedule (example only; NOT installed by M5.1.1)",
        "# Frequencies are sourced from data/jobs/config.json -> frequencies",
        "# M5.1.1: one unified entry point runs discover -> reverify -> quality -> publish in order",
        "# under an exclusive run lock; publish NEVER runs on a fixed time offset before reverify.",
        f"0 */{discovery_h} * * * cd {root} && {py} -m tools.jobs.run_cycle >> data/jobs/logs/cron-cycle.log 2>&1",
        f"# Optional full quality report at 23:50 every {max(1, quality_h // 24)} day(s):",
        f"50 23 */{max(1, quality_h // 24)} * * cd {root} && {py} -m tools.jobs.quality_check >> data/jobs/logs/cron-quality.log 2>&1",
        f"# frontend refresh runs in the browser every {refresh_m} minutes; no server job needed",
        "# Manual local entries (same ordered cycle; do not run these concurrently):",
        f"# cd {root} && {py} -m tools.jobs.run_cycle",
        f"# cd {root} && {py} -m tools.jobs.collect --mode discover",
        f"# cd {root} && {py} -m tools.jobs.collect --mode reverify",
        f"# cd {root} && {py} -m tools.jobs.build_public",
    ]
    task_xml = f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>CompactIndex jobs unified cycle (EXAMPLE ONLY - not registered by M5.1.1). Frequencies from data/jobs/config.json. Runs discover, reverify, quality and publish in order under an exclusive lock.</Description>
  </RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>2026-01-01T00:00:00</StartBoundary>
      <Repetition><Interval>PT{discovery_h}H</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
      <Enabled>true</Enabled>
      <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
  <Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><StartWhenAvailable>true</StartWhenAvailable></Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{py}</Command>
      <Arguments>-m tools.jobs.run_cycle</Arguments>
      <WorkingDirectory>{root}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""
    readme = (
        "CompactIndex jobs scheduler examples (NOT installed and NOT registered by M5.1.1)\n"
        f"discovery every {discovery_h}h, reverify every {reverify_h}h, full quality check every {quality_h}h,\n"
        f"frontend refresh every {refresh_m} minutes (browser-side), API cache bounded by remaining validity.\n"
        "M5.1.1 uses ONE unified entry point so publish always follows a successful reverify:\n"
        "  python -m tools.jobs.run_cycle\n"
        "The run lock prevents concurrent cycles; stale locks are recovered automatically.\n"
        "To enable later (requires explicit operator approval):\n"
        "  Windows: schtasks /Create /TN \"CompactIndex Jobs\" /XML data\\jobs\\schedule\\windows-task.xml\n"
        "  Linux/macOS: crontab data/jobs/schedule/crontab.example\n"
        "Manual local runs:\n"
        "  python -m tools.jobs.run_cycle\n"
        "  python -m tools.jobs.run_cycle --skip-discover   (reverify + publish only)\n"
        "  python -m tools.jobs.collect --mode reverify\n"
        "  python -m tools.jobs.collect --mode discover\n"
        "  python -m tools.jobs.quality_check\n"
        "  python -m tools.jobs.build_public\n"
        "  python -m tools.jobs.admin\n"
        "  python -m tools.jobs.serve\n"
    )
    return {"cron": "\n".join(cron) + "\n", "windows_task_xml": task_xml, "readme": readme,
            "frequencies": {"discovery_hours": discovery_h, "reverify_hours": reverify_h,
                            "full_quality_check_hours": quality_h, "frontend_refresh_minutes": refresh_m}}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Write scheduler examples from config (does not install)")
    ap.add_argument("--out-dir", default=SCHED_DIR)
    args = ap.parse_args(argv)
    s = build_schedule()
    os.makedirs(args.out_dir, exist_ok=True)
    for name, content in (("crontab.example", s["cron"]),
                          ("windows-task.xml", s["windows_task_xml"]),
                          ("README.txt", s["readme"]),
                          ("schedule.json", json.dumps(s["frequencies"], indent=1))):
        with open(os.path.join(args.out_dir, name), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
    print(f"Wrote scheduler examples to {args.out_dir} (not installed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
