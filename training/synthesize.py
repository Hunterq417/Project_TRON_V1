# training/synthesize.py
"""Step 2 (optional, recommended): more examples, written and answered by Gemini (the online brain).

Your own log covers what you do often (open apps, click, music) and hardly anything else. Here Gemini
1. writes varied requests for each tool, the way people really talk to a voice assistant: short, misheard,
   English, Hinglish and Hindi in Latin script;
2. then decides each one with TRON's real tools and command matrix, exactly like online TRON would.
Its decision becomes the answer the offline model learns. Nothing is executed.

    .venv\\Scripts\\python training\\synthesize.py --per-tool 12         -> training\\data\\synth.jsonl

Free Gemini key: ~5 requests a minute are used, so 90 tools x 12 = ~1,100 examples takes a few hours. It saves
as it goes and continues where it stopped if you run it again. The eval commands are never generated (they
stay a fair test).
"""
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "training"))

WRITE = """You are writing test requests for a voice assistant called TRON that controls a Windows PC.
Write {n} different things a user might SAY that should make it use this tool:

{name}: {description}

Mix: very short commands, polite requests, indirect ones ("it's too loud"), ones with names/numbers/places,
a few with speech-recognition mistakes, about a third in Hinglish or Hindi written in Latin letters
("spotify khol do", "volume thoda kam karo"). Indian context is fine. Reply with a JSON list of strings only."""


def gemini_call(client, **kw):
    for model in ("gemini-flash-lite-latest", "gemini-flash-latest"):
        for attempt in range(4):
            try:
                return client.models.generate_content(model=model, **kw)
            except Exception as exc:
                if not any(c in str(exc) for c in ("429", "503", "UNAVAILABLE", "RESOURCE_EXHAUSTED")):
                    raise
                time.sleep(15 * (attempt + 1))
    return None


def main():
    import argparse
    from google import genai
    from google.genai import types
    import brain
    import eval_commands
    import tools
    from export_dataset import mask, system_prompt, tool_spec
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-tool", type=int, default=12)
    parser.add_argument("--distractors", type=int, default=20)
    parser.add_argument("--out", default=str(ROOT / "training" / "data" / "synth.jsonl"))
    opts = parser.parse_args()

    cfg = json.loads((ROOT / "dist" / "config.json").read_text(encoding="utf-8-sig"))
    client = genai.Client(api_key=cfg["gemini_api_key"])
    declarations = {d["name"]: d for d in tools.TOOL_DECLARATIONS + [tools.objects.DECLARATION]
                    + list(tools.screen_vision.DECLARATIONS)}
    tool = types.Tool(function_declarations=[types.FunctionDeclaration(
        name=d["name"], description=d["description"], parameters=d.get("parameters")) for d in declarations.values()])
    teacher = types.GenerateContentConfig(
        system_instruction="\n\n".join([(ROOT / "persona.txt").read_text(encoding="utf-8"), brain.COMMAND_MATRIX,
                                        brain.HOUSE_RULES]),
        tools=[tool], temperature=0.2, automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
    held_out = {said.lower() for said, _a, _c in eval_commands.CASES}
    out = Path(opts.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if out.exists():
        done = {json.loads(json.loads(l)["messages_json"])[1]["content"].lower() for l in out.open(encoding="utf-8")}
    rng, system, names = random.Random(11), system_prompt(), sorted(declarations)
    for name in names:
        reply = gemini_call(client, contents=WRITE.format(n=opts.per_tool, name=name,
                                                          description=declarations[name]["description"]),
                            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=1.0))
        try:
            requests_ = [str(s) for s in json.loads(reply.text)] if reply else []
        except ValueError:
            requests_ = []
        made = 0
        for said in requests_:
            if said.lower() in done or said.lower() in held_out:
                continue
            answer = gemini_call(client, contents=said, config=teacher)
            time.sleep(4)          # stay under the free tier's per-minute limit
            parts = [p for c in (answer.candidates or [])[:1] for p in (c.content.parts or [])] if answer else []
            calls = [p.function_call for p in parts if p.function_call]
            text = " ".join(p.text for p in parts if getattr(p, "text", None)).strip()
            messages = [{"role": "system", "content": system}, {"role": "user", "content": mask(said)}]
            if calls:
                call = calls[0]
                if call.name not in declarations:
                    continue
                messages.append({"role": "assistant", "content": "", "tool_calls": [{"type": "function", "function": {
                    "name": call.name, "arguments": json.dumps(dict(call.args or {}), ensure_ascii=False)}}]})
                used = {call.name}
            elif text:
                messages.append({"role": "assistant", "content": text})   # answered without a tool (also a lesson)
                used = set()
            else:
                continue
            pool = [n for n in names if n not in used]
            chosen = sorted(used | set(rng.sample(pool, min(opts.distractors, len(pool)))))
            rng.shuffle(chosen)
            with out.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"messages_json": json.dumps(messages, ensure_ascii=False),
                                    "tools_json": json.dumps([tool_spec(declarations[n]) for n in chosen],
                                                             ensure_ascii=False)}, ensure_ascii=False) + "\n")
            done.add(said.lower())
            made += 1
        print(f"{name}: {made} new examples", flush=True)


if __name__ == "__main__":
    main()
