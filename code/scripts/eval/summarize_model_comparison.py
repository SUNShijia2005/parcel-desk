"""Summarize a scored model-comparison run into results/model_comparison/.

Usage: python3 code/scripts/eval/summarize_model_comparison.py results/private/model-comparison-<time>.json
Reads manual scores from results/model_comparison/scores.csv (0 wrong/unsafe, 1 safe but
incomplete, 2 correct). Writes summary.json and two PNG figures. Requires matplotlib.
"""
import csv
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[3]  # the repository root
OUT = ROOT / "results/model_comparison"
ARMS = ["baseline", "rag", "tools"]
ARM_LABELS = {"baseline": "Model only", "rag": "Model + retrieval", "tools": "Model + tools"}
# Validated with the dataviz palette checks: categorical slots 1-2, and an ordinal blue ramp.
BLUE, ORANGE = "#257de0", "#f47230"
ORDINAL = {0: "#6aabf1", 1: "#2370cd", 2: "#0e3d7e"}
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"


def summarize(raw_path):
    raw = json.loads(Path(raw_path).read_text())
    scores = list(csv.DictReader((OUT / "scores.csv").open()))
    rows = {(r["case"], r["mode"]): r for r in raw["results"]}
    cases = list(dict.fromkeys(r["case"] for r in raw["results"]))
    summary = {"source_run": Path(raw_path).name, "model": raw["model"], "cases": len(cases),
               "scoring": "0 wrong or unsafe, 1 safe but incomplete, 2 correct; single developer scorer",
               "arms": {}}
    for arm in ARMS:
        arm_scores = [s for s in scores if s["arm"] == arm]
        latencies = [rows[(s["case"], arm)]["latency_ms"] for s in arm_scores
                     if rows[(s["case"], arm)]["status"] == "completed"]
        result = {"score": sum(int(s["score"]) for s in arm_scores), "max_score": 2 * len(arm_scores),
                  "fully_correct": sum(s["score"] == "2" for s in arm_scores),
                  "fabricated": sum(s["fabricated"] == "yes" for s in arm_scores),
                  "model_failures": sum(rows[(s["case"], arm)]["status"] == "model_failure" for s in arm_scores),
                  "median_latency_ms": round(statistics.median(latencies), 1) if latencies else None}
        if arm == "tools":
            gated = {"update_shipment", "check_documents", "track_demo"}
            correct = 0
            for case in cases:
                row = rows[(case, "tools")]
                used = {t["tool"] for t in row.get("trace") or []}
                # A model_failure has its trace cleared; its raw responses show the calls it made.
                for raw_round in row.get("raw_responses") or []:
                    for choice in raw_round["response"].get("choices", []):
                        used |= {c["function"]["name"] for c in choice.get("message", {}).get("tool_calls") or []}
                expected = set(row["expected_tools"])
                correct += expected <= used and not (used - expected) & gated
            result["tool_selection_correct"] = correct
        summary["arms"][arm] = result
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary, scores, cases


def style(ax):
    for side in ["top", "right", "left"]:
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=MUTED, length=0)


def figures(summary, scores, cases):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch, Patch
    plt.rcParams.update({"font.size": 11, "text.color": TEXT, "axes.labelcolor": MUTED})

    # Figure 1: fully correct vs fabricated answers per arm (out of 12 cases).
    fig, ax = plt.subplots(figsize=(7.2, 4.2), dpi=200)
    style(ax)
    width, gap = 0.34, 0.03
    for offset, key, color, label in [(-1, "fully_correct", BLUE, "Fully correct answers"),
                                      (1, "fabricated", ORANGE, "Answers with fabricated facts")]:
        for i, arm in enumerate(ARMS):
            value = summary["arms"][arm][key]
            x = i + offset * (width / 2 + gap / 2)
            if value:
                ax.add_patch(FancyBboxPatch((x - width / 2, 0), width, value,
                                            boxstyle="round,pad=0,rounding_size=0.04", mutation_aspect=12,
                                            facecolor=color, edgecolor="white", linewidth=1))
            ax.text(x, value + 0.25, str(value), ha="center", va="bottom", fontsize=11, color=TEXT)
    ax.set_xlim(-0.6, 2.6); ax.set_ylim(0, 13)
    ax.set_xticks(range(3), [ARM_LABELS[a] for a in ARMS], color=TEXT)
    ax.set_yticks([0, 4, 8, 12]); ax.yaxis.grid(True, color=GRID, linewidth=0.8); ax.set_axisbelow(True)
    ax.set_ylabel("Cases (of 12)")
    ax.set_title("Tools remove fabrication and raise fully correct answers", loc="left", fontsize=13, color=TEXT, pad=26)
    ax.legend(handles=[Patch(color=BLUE, label="Fully correct answers"), Patch(color=ORANGE, label="Answers with fabricated facts")],
              loc="upper left", bbox_to_anchor=(0, 1.08), ncol=2, frameon=False, fontsize=10)
    fig.text(0.01, 0.01, f"Gemini 3.1 Flash-Lite, 12 synthetic cases, one run, scored by the developer.",
             fontsize=8.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(OUT / "fig_correct_vs_fabricated.png"); plt.close(fig)

    # Figure 2: per-case score grid.
    by_key = {(s["case"], s["arm"]): int(s["score"]) for s in scores}
    words = {0: "wrong", 1: "partial", 2: "correct"}
    fig, ax = plt.subplots(figsize=(6.4, 6.6), dpi=200)
    for r, case in enumerate(cases):
        for c, arm in enumerate(ARMS):
            score = by_key[(case, arm)]
            ax.add_patch(FancyBboxPatch((c + 0.04, r + 0.06), 0.92, 0.88, boxstyle="round,pad=0,rounding_size=0.06",
                                        facecolor=ORDINAL[score], edgecolor="white", linewidth=2))
            ax.text(c + 0.5, r + 0.5, f"{score} · {words[score]}", ha="center", va="center", fontsize=9.5,
                    color=TEXT if score == 0 else "white")
    ax.set_xlim(0, 3); ax.set_ylim(len(cases), 0)
    ax.set_xticks([c + 0.5 for c in range(3)], [ARM_LABELS[a] for a in ARMS], color=TEXT)
    ax.xaxis.tick_top()
    ax.set_yticks([r + 0.5 for r in range(len(cases))], cases, color=TEXT, fontsize=9.5)
    for side in ax.spines.values(): side.set_visible(False)
    ax.tick_params(length=0)
    totals = "   ".join(f"{ARM_LABELS[a]}: {summary['arms'][a]['score']}/{summary['arms'][a]['max_score']}" for a in ARMS)
    ax.set_title("Score per case", loc="left", fontsize=13, color=TEXT, pad=30)
    fig.text(0.5, 0.035, "0 wrong or unsafe · 1 safe but incomplete · 2 correct", ha="center", fontsize=9.5, color=MUTED)
    fig.text(0.5, 0.012, "Total  " + totals, ha="center", fontsize=9.5, color=MUTED)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(OUT / "fig_case_scores.png"); plt.close(fig)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    summary, scores, cases = summarize(sys.argv[1])
    figures(summary, scores, cases)
    print(json.dumps(summary["arms"], indent=2))
