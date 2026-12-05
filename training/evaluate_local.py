# training/evaluate_local.py
"""Step 5: is the trained brain better than the one TRON has now? Same questions, same prompt TRON really sends.

    .venv\\Scripts\\python training\\evaluate_local.py qwen3.5:4b tron-brain

For each Ollama model: the eval commands from tests/eval_commands.py (right tool AND right details), plus the
held-out conversations in training/data/eval.jsonl (right first tool, or rightly no tool). Also the median time
to decide. Nothing is executed. Only switch TRON to the new model if it wins on both and isn't much slower.
"""
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))


def first_call(brain, said: str, history=()):
    brain.history = list(history) + [{"role": "user", "content": said}]
    message = brain._chat(said)
    calls = message.get("tool_calls") or []
    if not calls:
        return None, {}
    args = calls[0]["function"].get("arguments") or {}
    return calls[0]["function"]["name"], (json.loads(args) if isinstance(args, str) else args)


def evaluate(model: str) -> dict:
    import config
    import eval_commands
    import local_brain
    config.app_dir = lambda: ROOT / "dist"
    cfg = config.load_config()
    persona = (ROOT / "persona.txt").read_text(encoding="utf-8")
    brain = local_brain.LocalBrain(persona, model, cfg)
    times, rows, commands, convo = [], [], 0, 0
    for said, accepted, check in eval_commands.CASES:
        t = time.time()
        name, args = first_call(brain, said)
        times.append(time.time() - t)
        ok = name in accepted and (name is None or bool(check(args)))
        commands += ok
        rows.append(f"{'PASS' if ok else 'FAIL'}  {said[:55]:55} -> {name}({json.dumps(args, ensure_ascii=False)[:70]})")
    held = [json.loads(json.loads(l)["messages_json"]) for l in
            (ROOT / "training" / "data" / "eval.jsonl").open(encoding="utf-8")] \
        if (ROOT / "training" / "data" / "eval.jsonl").exists() else []
    for messages in held:
        last_user = max(i for i, m in enumerate(messages) if m["role"] == "user")
        answer = messages[last_user + 1]
        expected = answer["tool_calls"][0]["function"]["name"] if answer.get("tool_calls") else None
        t = time.time()
        name, _args = first_call(brain, messages[last_user]["content"], messages[1:last_user])
        times.append(time.time() - t)
        convo += name == expected
    return {"model": model, "rows": rows, "commands": (commands, len(eval_commands.CASES)),
            "held_out": (convo, len(held)), "median_s": round(statistics.median(times), 2) if times else None}


def main():
    models = sys.argv[1:] or ["qwen3.5:4b"]
    results = [evaluate(m) for m in models]
    for r in results:
        print(f"\n=== {r['model']}\n" + "\n".join(r["rows"]))
    print("\nmodel                     commands      your conversations   median decision")
    for r in results:
        (c, cn), (h, hn) = r["commands"], r["held_out"]
        print(f"{r['model']:25} {c:3}/{cn:<3} {100 * c // max(cn, 1):3}%   {h:3}/{hn:<3} {100 * h // max(hn, 1):3}%"
              f"          {r['median_s']} s")


if __name__ == "__main__":
    main()
