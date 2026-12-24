"""Talk to the Sentinel copilot from the terminal.

    export ANTHROPIC_API_KEY=sk-ant-...
    uvicorn server:app --port 8000          # in one terminal
    python chat.py --trader 1               # in another
"""
import argparse

import httpx


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--trader", type=int, default=1)
    p.add_argument("--url", default="http://127.0.0.1:8000")
    a = p.parse_args()
    print("Sentinel copilot. Ask about your trades, risk or the market. Ctrl+C to quit.\n")
    while True:
        try:
            q = input("you> ").strip()
        except (KeyboardInterrupt, EOFError):
            break
        if not q:
            continue
        r = httpx.post(f"{a.url}/copilot/{a.trader}", json={"question": q}, timeout=60)
        if r.status_code != 200:
            print(f"error {r.status_code}: {r.json().get('detail')}\n")
            continue
        ans = r.json()
        tools = ", ".join(c["tool"] for c in ans["tool_calls"]) or "none"
        print(f"\nsentinel> {ans['text']}\n"
              f"  [tools: {tools} | tokens: {ans['input_tokens']} in / {ans['output_tokens']} out]\n")


if __name__ == "__main__":
    main()
