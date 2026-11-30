"""
Where does the time go?   Run:  python -m chatbot.diagnose

Times each part of the chatbot separately against your REAL services, so a slow answer can be traced to one cause:
MongoDB Atlas, the embedding API, the chat model, or the tool loop.
"""
import argparse
import logging
import time

from app import config

logging.basicConfig(level=logging.WARNING, format="   log: %(message)s")


def timed(label, fn):
    start = time.perf_counter()
    try:
        result = fn()
        print(f"[ OK ] {label:<44}{time.perf_counter() - start:7.2f}s")
        return result
    except Exception as exc:
        print(f"[FAIL] {label:<44}{time.perf_counter() - start:7.2f}s   {type(exc).__name__}: {str(exc)[:160]}")
        return None


def compare_models(models: list) -> None:
    """Time the same tiny request on several chat models (each capped at 30 s, no retries)."""
    from chatbot.llm import GeminiLLM, LLMError
    print(f"Comparing chat models (thinking level: {config.GEMINI_THINKING_LEVEL or 'default'}). One tiny request each.\n")
    for name in models:
        start = time.perf_counter()
        try:
            llm = GeminiLLM(model=name)
            result = llm.generate("Reply with the single word OK.", [llm.user_message("ping")], [])
            print(f"[ OK ] {name:<30}{time.perf_counter() - start:7.2f}s   reply: {result.text[:20]!r}")
        except LLMError as exc:
            print(f"[FAIL] {name:<30}{time.perf_counter() - start:7.2f}s   {str(exc)[:130]}")
        except Exception as exc:
            print(f"[FAIL] {name:<30}{time.perf_counter() - start:7.2f}s   {type(exc).__name__}: {str(exc)[:130]}")
    print("\nPick the fastest that works, put it in .env as GEMINI_CHAT_MODEL=..., then run the normal diagnose again.")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m chatbot.diagnose")
    parser.add_argument("--models", nargs="*", metavar="MODEL",
                        help="compare chat model speed instead (no names = a sensible default list)")
    args = parser.parse_args()
    if args.models is not None:
        candidates = args.models or [config.GEMINI_CHAT_MODEL, "gemini-3.5-flash-lite", "gemini-3.5-flash"]
        compare_models(list(dict.fromkeys(candidates)))            # de-duplicated, order kept
        return
    print(f"chat model: {config.GEMINI_CHAT_MODEL} | thinking: {config.GEMINI_THINKING_LEVEL or 'default'} | "
          f"embeddings: {config.EMBEDDING_PROVIDER}:{config.GEMINI_EMBED_MODEL}\n")

    from app.db import get_db
    from chatbot.catalog import Catalog

    def public_ip() -> str:
        import urllib.request
        return urllib.request.urlopen("https://api.ipify.org", timeout=5).read().decode().strip()

    ip = timed("0. Your public IP address", public_ip)
    if ip:
        print(f"         {ip}   <- this must be on the Atlas allow list (Security > Network Access)")
    db = get_db()
    if timed("1. MongoDB Atlas: connect + ping", lambda: db.command("ping")) is None:
        print("         HINT: 'SSL handshake failed / TLSV1_ALERT_INTERNAL_ERROR' or a timeout usually means Atlas is refusing\n"
              "         your IP. Add the IP above in Atlas > Security > Network Access, wait ~1 minute, run this again.\n"
              "         Also check the cluster is not paused (Resume button) and try turning a VPN off/on.")
    timed("2. MongoDB: second ping (network round trip)", lambda: db.command("ping"))
    items = timed("3. MongoDB: load the whole menu", lambda: Catalog(db).items())
    if items is not None:
        print(f"         ({len(items)} menu items found)")

    from app.embeddings import get_embedder
    embedder = timed("4. Embeddings: create client", get_embedder)
    if embedder:
        timed("5. Embeddings: embed one question", lambda: embedder.embed_query("spicy chicken with rice"))

    from chatbot.llm import GeminiLLM
    llm = timed("6. Chat model: create client", GeminiLLM)
    if llm:
        timed("7. Chat model: one plain answer (no tools)",
              lambda: llm.generate("Reply with the single word OK.", [llm.user_message("ping")], []))

    if llm and items:
        from chatbot.factory import build_agent
        agent = timed("8. Build the chat agent", lambda: build_agent(db=db, llm=llm))
        if agent:
            question = "What is the price of the chicken biryani?"
            reply = timed(f"9. FULL QUESTION: {question[:26]}…", lambda: agent.chat(question))
            if reply:
                print(f"\nAnswer: {reply.text}\n")
                print(f"Time split: {reply.seconds}")
                for entry in reply.tool_log:
                    print(f"   tool {entry['tool']:<20}{entry['seconds']:6.2f}s  args={entry['args']}")
    print("\nHow to read this: a step above ~3 s is the suspect. Step 2 is your network distance to Atlas; "
          "step 5 the embedding API; step 7 the chat model.")


if __name__ == "__main__":
    main()
