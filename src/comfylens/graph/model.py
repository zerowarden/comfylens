"""Graph model of a ComfyUI API prompt."""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any

from comfylens.metadata import is_api_node


@dataclass(frozen=True, slots=True)
class Link:
    src: str  # node id (opaque string)
    slot: int  # output index on src


@dataclass(frozen=True, slots=True)
class Node:
    id: str
    class_type: str
    title: str | None  # _meta.title
    inputs: Mapping[str, Any]  # literal values or Link
    extra: Mapping[str, Any]  # other node-level keys, e.g. is_changed


def input_link(node: Node, name: str) -> Link | None:
    """The link on input `name`, or None when it is absent or literal."""
    value = node.inputs.get(name)
    return value if isinstance(value, Link) else None


def input_literal(node: Node, name: str) -> Any:
    """The literal value of input `name`; None when absent or linked."""
    value = node.inputs.get(name)
    return None if isinstance(value, Link) else value


@dataclass(frozen=True, slots=True)
class Graph:
    nodes: Mapping[str, Node]
    # src id -> ((dst id, input name, slot), ...)
    consumers: Mapping[str, tuple[tuple[str, str, int], ...]] = field(
        default_factory=lambda: MappingProxyType({})
    )
    # (node id, input name) of links that never executed: the branch a constant switch did not
    # select. Set by the caller before reachability analysis; every upstream walk skips them.
    inactive: frozenset[tuple[str, str]] = frozenset()


def with_inactive(graph: Graph, inactive: frozenset[tuple[str, str]]) -> Graph:
    """A copy of `graph` whose upstream walks skip the links a switch did not execute."""
    return replace(graph, inactive=inactive)


def parse_graph(prompt: Mapping[str, Any]) -> Graph:
    """Build a Graph from an API prompt. Entries that are not nodes are skipped."""
    raw = {str(k): v for k, v in prompt.items() if is_api_node(v)}
    nodes: dict[str, Node] = {}
    consumers: dict[str, list[tuple[str, str, int]]] = {}
    for node_id, value in raw.items():
        inputs: dict[str, Any] = {}
        for name, v in value["inputs"].items():
            if _is_link(v, raw):
                inputs[name] = link = Link(v[0], v[1])
                consumers.setdefault(link.src, []).append((node_id, name, link.slot))
            else:
                inputs[name] = v
        meta = value.get("_meta")
        title = meta.get("title") if isinstance(meta, dict) else None
        nodes[node_id] = Node(
            id=node_id,
            class_type=value["class_type"],
            title=title if isinstance(title, str) else None,
            inputs=MappingProxyType(inputs),
            extra=MappingProxyType(
                {k: v for k, v in value.items() if k not in ("class_type", "inputs", "_meta")}
            ),
        )
    return Graph(
        MappingProxyType(nodes),
        MappingProxyType({k: tuple(v) for k, v in consumers.items()}),
    )


def _is_link(value: Any, nodes: Mapping[str, Any]) -> bool:
    # Exactly [node id in this graph, int]. Every other value is literal, including other lists.
    return (
        isinstance(value, list)
        and len(value) == 2
        and isinstance(value[0], str)
        and value[0] in nodes
        and isinstance(value[1], int)
        and not isinstance(value[1], bool)
    )
