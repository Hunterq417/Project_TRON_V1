# training/export_dataset.py
"""Step 1: turn TRON's own conversation log into training examples for the offline brain.

Most of the log was decided by Gemini (online TRON), so this is distillation: the small offline model learns to
choose the tools Gemini chose, for the things YOU actually say, in your words (Hinglish included).

    .venv\\Scripts\\python training\\export_dataset.py                 -> training\\data\\train.jsonl, eval.jsonl
    .venv\\Scripts\\python training\\export_dataset.py --distractors 20

Each line: {"messages_json": ..., "tools_json": ...} (strings, so Colab's dataset loader never trips over
tool arguments of different shapes). Left out: turns you corrected right after ("you're wrong", "galat"),
silent turns, tools that no longer exist. Emails and phone numbers are masked. Split by conversation, so no
conversation is in both train and eval.
"""
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

CORRECTION = re.compile(r"\b(you'?re wrong|wrong|not that|i said|i meant|that's not|galat|nahi[n]? yaar|why did you)\b",
                        re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"(?<!\d)(?:\+?\d[\d -]{8,}\d)(?!\d)")
HISTORY_TURNS = 3          # earlier turns of the same conversation kept as context ("close it", "that one")


def mask(text: str) -> str:
    return PHONE.sub("<phone>", EMAIL.sub("<email>", text))


def parse_call(line: str):
    """'name(a="x", n=2) -> result' -> (name, {"a": "x", "n": 2}, "result"); None if it doesn't parse."""
    match = re.match(r"(\w+)\((.*?)\) -> (.*)$", line)
    if not match:
        return None
    name, inside, result = match.groups()
    # the args are k=<json>, k=<json>: decode each JSON value in turn (values may contain commas and brackets)
    args, decoder, i = {}, json.JSONDecoder(), 0
    text = line[len(name) + 1:]
    while i < len(text) and text[i] != ")":
        key = re.match(r"\s*(\w+)=", text[i:])
        if not key:
            return None
        i += key.end()
        try:
            value, used = decoder.raw_decode(text[i:])
        except ValueError:
            return None
        args[key.group(1)] = value
        i += used
        if text[i:i + 2] == ", ":
            i += 2
    rest = text[i:]
    result = rest[len(") -> "):] if rest.startswith(") -> ") else result
    return name, args, result


def sessions(log: str):
    """[[turn, ...], ...]: a turn is {"user": str, "calls": [(name, args, result)], "reply": str}."""
    out = []
    for block in re.split(r"^===== .* =====$", log, flags=re.M):
        turns = []
        for line in block.splitlines():
            if line.startswith("YOU:"):
                turns.append({"user": line[4:].strip(), "calls": [], "reply": ""})
            elif turns and line.startswith("DID:"):
                call = parse_call(line[4:].strip())
                if call:
                    turns[-1]["calls"].append(call)
                else:
                    turns[-1]["broken"] = True
            elif turns and line.startswith("TRON:"):
                turns[-1]["reply"] = (turns[-1]["reply"] + " " + line[5:].strip()).strip()
        if turns:
            out.append(turns)
    return out


def tool_spec(decl: dict) -> dict:
    return {"type": "function", "function": {"name": decl["name"], "description": decl.get("description", ""),
                                             "parameters": decl.get("parameters") or {"type": "object", "properties": {}}}}


def system_prompt() -> str:
    """The offline brain's real system prompt, minus the parts that change every time (memories, the clock)."""
    import brain
    import local_brain
    persona = (ROOT / "persona.txt").read_text(encoding="utf-8") if (ROOT / "persona.txt").exists() else \
        "You are TRON, a voice assistant that controls the user's Windows PC. Address the user as sir."
    return "\n\n".join([persona, local_brain.RESPONSE_RULES, local_brain.INTERPRETATION_RULES,
                        brain.COMMAND_MATRIX, brain.HOUSE_RULES])


def examples(all_sessions, declarations: dict, distractors: int, rng: random.Random):
    system = system_prompt()
    names = sorted(declarations)
    for convo in all_sessions:
        rows = []
        for i, turn in enumerate(convo):
            nxt = convo[i + 1]["user"] if i + 1 < len(convo) else ""
            if turn.get("broken") or CORRECTION.search(nxt) or not (turn["calls"] or turn["reply"]):
                continue
            if any(name not in declarations for name, _a, _r in turn["calls"]):
                continue
            messages = [{"role": "system", "content": system}]
            for earlier in convo[max(0, i - HISTORY_TURNS):i]:
                if earlier["reply"]:
                    messages += [{"role": "user", "content": mask(earlier["user"])},
                                 {"role": "assistant", "content": mask(earlier["reply"])}]
            messages.append({"role": "user", "content": mask(turn["user"])})
            for name, args, result in turn["calls"]:
                messages.append({"role": "assistant", "content": "", "tool_calls": [
                    {"type": "function", "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}]})
                messages.append({"role": "tool", "name": name, "content": mask(result)[:1200]})
            if turn["reply"]:
                messages.append({"role": "assistant", "content": mask(turn["reply"])})
            elif messages[-1]["role"] == "tool":
                continue          # an action with no spoken answer: nothing for the model to end on
            used = {name for name, _a, _r in turn["calls"]}
            pool = [n for n in names if n not in used]
            chosen = sorted(used | set(rng.sample(pool, min(distractors, len(pool)))))
            rng.shuffle(chosen)
            rows.append({"messages_json": json.dumps(messages, ensure_ascii=False),
                         "tools_json": json.dumps([tool_spec(declarations[n]) for n in chosen], ensure_ascii=False)})
        if rows:
            yield rows


def main():
    import argparse
    import tools
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", default=str(ROOT / "dist" / "logs" / "conversation_log.txt"))
    parser.add_argument("--out", default=str(ROOT / "training" / "data"))
    parser.add_argument("--distractors", type=int, default=20,
                        help="other tools shown with each example (more = closer to real use, longer to train)")
    parser.add_argument("--eval-share", type=float, default=0.1)
    opts = parser.parse_args()
    rng = random.Random(7)
    declarations = {d["name"]: d for d in tools.TOOL_DECLARATIONS + [tools.objects.DECLARATION]
                    + [d for d in tools.screen_vision.DECLARATIONS]}
    log = Path(opts.log).read_text(encoding="utf-8", errors="replace")
    groups = list(examples(sessions(log), declarations, opts.distractors, rng))
    rng.shuffle(groups)
    cut = max(1, int(len(groups) * opts.eval_share))
    out = Path(opts.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, part in (("eval", groups[:cut]), ("train", groups[cut:])):
        rows = [row for group in part for row in group]
        with open(out / f"{name}.jsonl", "w", encoding="utf-8") as f:
            f.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
        print(f"{name}: {len(rows)} examples from {len(part)} conversations -> {out / (name + '.jsonl')}")


if __name__ == "__main__":
    main()
