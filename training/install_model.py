# training/install_model.py
"""Step 6: put the trained brain into Ollama as "tron-brain", with the base model's chat and tool template.

    .venv\\Scripts\\python training\\install_model.py C:\\Users\\you\\Downloads\\tron-brain.Q4_K_M.gguf

The GGUF from Colab holds the weights; how Ollama talks to it (the chat template that carries tool calls) is
copied from the official base model, so tool calling works the same as before training.
"""
import re
import subprocess
import sys
from pathlib import Path

BASE = "qwen3:4b-instruct"     # Ollama's build of the model the notebook trains (Qwen3-4B-Instruct-2507)
NAME = "tron-brain"


def main():
    if len(sys.argv) < 2 or not Path(sys.argv[1]).is_file():
        sys.exit("usage: install_model.py <path to the .gguf from Colab>")
    gguf = Path(sys.argv[1]).resolve()
    subprocess.run(["ollama", "pull", BASE], check=True)
    base = subprocess.run(["ollama", "show", BASE, "--modelfile"], check=True, capture_output=True,
                          text=True, encoding="utf-8").stdout
    modelfile = re.sub(r"^FROM .*$", f"FROM {gguf}", base, count=1, flags=re.M)
    if "TEMPLATE" not in modelfile:
        sys.exit("the base model has no chat template; tool calls would not work - stopping")
    target = gguf.with_name("Modelfile.tron-brain")
    target.write_text(modelfile, encoding="utf-8")
    subprocess.run(["ollama", "create", NAME, "-f", str(target)], check=True)
    print(f"\ninstalled '{NAME}'. Compare it before switching TRON to it:\n"
          f"  .venv\\Scripts\\python training\\evaluate_local.py qwen3.5:4b {NAME}")


if __name__ == "__main__":
    main()
