"""A per-behavior queue for investigations that cannot be inferred from symbol counts."""

from __future__ import annotations

from .model import DOMAINS, unique
from .sources import HERE, read


def topics(findings: dict, contracts: dict) -> list[dict]:
    selected = []
    groups = read(HERE / "scope.json")
    if {d["domain"] for d in groups} != DOMAINS - {"other"}:
        raise ValueError("Incomplete scope classification")
    for group in groups:
        for row in group["topics"]:
            sources = row["related"]
            if len(set(sources)) != len(sources):
                raise ValueError(f"Duplicate scope evidence {row['id']}")
            for key in sources:
                if key in findings or key in contracts:
                    continue
                path = (HERE / key).resolve()
                if not path.is_relative_to(HERE) or not path.is_file() or path.suffix != ".json":
                    raise ValueError(f"Unknown scope reference {key}")
            selected.append(
                dict(
                    **row,
                    domain=group["domain"],
                    area=group["title"],
                    investigate=group["investigate"],
                    status="REVIEW_REQUIRED" if sources else "NO_LINK",
                )
            )
    unique(selected)
    return selected


def markdown(rows: list[dict]) -> str:
    lines = [
        "# Behavioral investigation queue",
        "",
        "Each topic remains open at the level of its full contract. References identify specific branches, partial observations or adjacent responsibilities. Even a reviewed topic can include unknown behavior. NO_LINK means no evidence has been attached here. It does not imply an absent feature.",
        "",
        "Review IDs resolve in findings.md, paired contract names in observations.json and historical filenames under the audit directory in Git. Check each source revision before reuse.",
        "",
    ]
    last = ""
    for index, row in enumerate(rows):
        if row["area"] != last:
            last = row["area"]
            lines.extend(
                [
                    "## " + last,
                    "",
                    row["investigate"],
                    "",
                    "| ID | Responsibility | Related review, contract or file |",
                    "|---|---|---|",
                ]
            )
        related = ", ".join(f"`{key}`" for key in row["related"]) or "**NO_LINK**"
        lines.append(f"| {row['id']} | {row['name']} | {related} |")
        if index + 1 == len(rows) or row["area"] != rows[index + 1]["area"]:
            lines.append("")
    return "\n".join(lines)
