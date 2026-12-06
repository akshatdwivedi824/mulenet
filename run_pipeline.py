"""Run the whole MuleNet pipeline in order, with checks:  python run_pipeline.py"""
import subprocess
import sys

STEPS = [
    "pipeline/generate_data.py", "scripts/check_data.py",
    "pipeline/build_graph.py", "pipeline/build_features.py", "scripts/check_features.py",
    "pipeline/train_models.py", "pipeline/detect_rings.py", "scripts/check_models.py",
    "scripts/check_api.py",
]
for step in STEPS:
    print(f"\n{'=' * 70}\n>>> python {step}\n{'=' * 70}", flush=True)
    if subprocess.run([sys.executable, step]).returncode != 0:
        sys.exit(f"\nSTOPPED: {step} failed. Paste the output above to debug.")
print("\nAll steps passed. Start the API with:  uvicorn api.main:app --reload --port 8000")
