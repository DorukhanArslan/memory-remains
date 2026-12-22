"""Add a local recall node to a single-user LangGraph app. No model or API key required.

Install the langgraph extra and run this file. See examples/langgraph_agent.py for
a complete chat agent with tools and conversation history.
"""

from typing import NotRequired, TypedDict

from langgraph.graph import END, START, StateGraph

from memory_remains import Memory


class State(TypedDict):
    query: str
    context: NotRequired[list[str]]


def build_graph(memory: Memory):
    def recall(state: State) -> dict[str, list[str]]:
        result = memory.search(state["query"], corpus="memory", max_results=3)
        if result.get("disabled") or result.get("stale"):
            raise RuntimeError(result.get("warning") or "Memory search is unavailable or stale")
        return {"context": [hit["snippet"] for hit in result["results"]]}

    graph = StateGraph(State)
    graph.add_node("recall", recall)
    graph.add_edge(START, "recall")
    # In your app, route to the node that reads state["context"] as reference data.
    graph.add_edge("recall", END)
    return graph.compile()


def main() -> None:
    with Memory.from_workspace("agent-memory") as memory:
        write = memory.curator().upsert_user_directive("Use metric units.")
        if write.after_write_error:
            raise RuntimeError(write.after_write_error)
        graph = build_graph(memory)
        result = graph.invoke({"query": "metric"})
        print(*result["context"], sep="\n")


if __name__ == "__main__":
    main()
