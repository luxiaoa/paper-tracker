#!/usr/bin/env python3
"""Paper Tracker Agent — command-line entry point.

Examples:
    python run.py                       # run once, using .env settings
    python run.py --once                # force a single run
    python run.py --schedule            # run on a schedule (定时启动)
    python run.py --profile profiles/llm_agents.yaml
    python run.py --source openalex --schedule
"""

import argparse
import logging

from paper_tracker.config import get_config, validate_config
from paper_tracker.profile import load_profile
from paper_tracker.runner import run_once
from paper_tracker.scheduler import run_scheduled


def parse_args():
    parser = argparse.ArgumentParser(description="Configurable academic paper tracker.")
    parser.add_argument("--profile", help="Path to a YAML research profile (overrides PROFILE env).")
    parser.add_argument("--source", help="Paper source override (overrides PAPER_SOURCE env).")
    parser.add_argument("--once", action="store_true", help="Run a single pass and exit.")
    parser.add_argument("--schedule", action="store_true", help="Run continuously on a schedule.")
    return parser.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    args = parse_args()

    config = get_config()
    if args.profile:
        config.profile_path = args.profile
    if args.source:
        config.paper_source = args.source.strip().lower()
    if args.once:
        config.run_mode = "once"
    if args.schedule:
        config.run_mode = "schedule"

    validate_config(config)
    profile = load_profile(config.profile_path)

    if config.run_mode == "schedule":
        run_scheduled(
            run_fn=lambda: run_once(config, profile),
            schedule_time=config.schedule_time,
            interval_hours=config.schedule_interval_hours,
        )
    else:
        run_once(config, profile)


if __name__ == "__main__":
    main()
