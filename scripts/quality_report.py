"""Create an offline, interactive comparison from evaluate_quality results."""
import json
from pathlib import Path
import sys

def report(root):
    results = [json.loads((root/f"{h}.json").read_text(encoding="utf-8"))
               for h in [540,720,1080,"720-track","1080-track"]]
    reference = [(f["frame"],f["reference"]) for f in results[0]["frames"]]
    for run in results:
        if ([(f["frame"],f["reference"]) for f in run["frames"]] != reference
            or run["train"] != results[0]["train"] or run["checkpoint"] != results[0]["checkpoint"]):
            raise ValueError("Inconsistent views, splits or training steps")
        for i in range(len(reference)):
            for tag in (run["tag"], "ref"):
                if not (root/f"{tag}-{i}.png").is_file():
                    raise ValueError("Missing comparison image")
    data = json.dumps(results, ensure_ascii=True).replace("<", r"\u003c")
    template = Path(__file__).with_name("quality_report.html").read_text(encoding="utf-8-sig")
    (root/"index.html").write_text(template.replace("/*RESULTS*/[]",data), encoding="utf-8")
    for run in results:
        print(run["height"], run["metrics"])
    print(root/"index.html")

if __name__ == "__main__":
    report(Path(sys.argv[1]))

