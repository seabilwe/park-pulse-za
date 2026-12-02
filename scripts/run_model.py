"""Run PARK-PULSE ZA end to end: python scripts/run_model.py [config]"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from parkpulse.run import run  # noqa: E402

if __name__ == "__main__":
    cfg = sys.argv[1] if len(sys.argv) > 1 else "config/park_pulse_za.yaml"
    run(cfg, root=ROOT)
