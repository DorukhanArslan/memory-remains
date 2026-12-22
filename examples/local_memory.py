"""Save an explicit preference or look it up in a single-user project."""

import argparse

from memory_remains import Memory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["remember", "recall"])
    parser.add_argument("text", help="A preference to save or keywords to find")
    args = parser.parse_args()

    with Memory.from_workspace("agent-memory") as memory:
        if args.action == "remember":
            write = memory.curator().upsert_user_directive(args.text)
            if write.after_write_error:
                raise RuntimeError(write.after_write_error)
            print(write.action)
        else:
            result = memory.search(args.text, corpus="memory", max_results=3)
            if result.get("disabled") or result.get("stale"):
                raise RuntimeError(result.get("warning") or "Memory search is unavailable or stale")
            hits = result["results"]
            print("\n\n".join(hit["snippet"] for hit in hits) or "No matches.")


if __name__ == "__main__":
    main()
