"""Trace a sampler's positive or negative conditioning back to its prompt text."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from types import MappingProxyType

from comfylens.extract import strings
from comfylens.extract.registry import REGISTRY, Entry, Role
from comfylens.extract.switches import through_switches
from comfylens.extract.values import read_float
from comfylens.graph import Graph, Link, Node, Reachability
from comfylens.warn import Code, Warn

HEURISTIC_MIN_CHARS = 20


@dataclass(frozen=True, slots=True)
class SideTrace:
    prompt: str | None = None
    encoders: tuple[str, ...] = ()  # text encoder ids, topological order
    guidance: float | None = None  # FluxGuidance
    encoder_guidance: float | None = None  # CLIPTextEncodeFlux, used only without FluxGuidance
    warnings: tuple[Warn, ...] = ()


@dataclass(frozen=True, slots=True)
class _Walk:
    graph: Graph
    encoders: tuple[str, ...] = ()
    guidance: float | None = None
    encoder_guidance: float | None = None
    warnings: tuple[Warn, ...] = ()
    texts: tuple[tuple[str, str], ...] = ()  # (node id, text)
    zeroed: bool = False  # a branch's prompt is the empty string


def _warn(walk: _Walk, code: Code, node_id: str | None, message: str) -> _Walk:
    return replace(walk, warnings=(*walk.warnings, Warn(code, node_id, message)))


def trace_side(graph: Graph, reach: Reachability, links: Sequence[Link]) -> SideTrace:
    """Depth first from the sampler's links, each link once; each node read by its role."""
    walk = _Walk(graph)
    stack, seen = list(reversed(tuple(links))), set[Link]()
    while stack:
        popped = stack.pop()
        link = through_switches(graph, popped)
        if link is None:
            walk = _warn(
                walk,
                Code.PROMPT_UNRESOLVED,
                popped.src,
                "a switch chooses the conditioning at run time",
            )
        elif link not in seen:
            seen.add(link)
            walk, followed = _visit(walk, graph.nodes[link.src], link)
            stack += followed
    return _finish(walk, reach)


def _visit(walk: _Walk, node: Node, link: Link) -> tuple[_Walk, list[Link]]:
    """Read one node into `walk`; returns the new walk and the links to follow from it."""
    entry = REGISTRY.get(node.class_type)
    visitor = _VISITORS.get(entry.role) if entry else None
    return visitor(walk, node, entry, link) if visitor and entry else _visit_unknown(walk, node)


def _visit_encoder(walk: _Walk, node: Node, entry: Entry, link: Link) -> tuple[_Walk, list[Link]]:
    guidance = walk.encoder_guidance
    if guidance is None:
        guidance = read_float(walk.graph, node, entry, "guidance")
    generated: list[str] = []
    text = _encoder_text(walk.graph, node, entry.slots.get(link.slot, ()), generated)
    warnings = (*walk.warnings, *generated_warnings(walk.graph, generated))
    walk = replace(
        walk,
        encoders=(*walk.encoders, node.id),
        encoder_guidance=guidance,
        warnings=warnings,
    )
    if text is None:
        return (
            _warn(walk, Code.PROMPT_UNRESOLVED, node.id, f"no text for output slot {link.slot}"),
            [],
        )
    return replace(walk, texts=(*walk.texts, (node.id, text))), []


def _visit_zero(walk: _Walk, node: Node, entry: Entry, link: Link) -> tuple[_Walk, list[Link]]:
    return replace(walk, zeroed=True), []


def _visit_pass(walk: _Walk, node: Node, entry: Entry, link: Link) -> tuple[_Walk, list[Link]]:
    guidance = walk.guidance
    if guidance is None:  # nearest the sampler is the one in effect
        guidance = read_float(walk.graph, node, entry, "guidance")
    return (
        replace(walk, guidance=guidance),
        _linked(node, lambda name: name.startswith("conditioning")),
    )


_VISITORS: Mapping[Role, Callable[[_Walk, Node, Entry, Link], tuple[_Walk, list[Link]]]] = (
    MappingProxyType(
        {
            Role.TEXT_ENCODER: _visit_encoder,
            Role.CONDITIONING_ZERO: _visit_zero,
            Role.CONDITIONING_PASS: _visit_pass,
        }
    )
)


def _visit_unknown(walk: _Walk, node: Node) -> tuple[_Walk, list[Link]]:
    """A node of no known role: its longest long-enough string input is taken as the prompt,
    else its conditioning-like inputs are followed."""
    literals = [
        v for v in node.inputs.values() if isinstance(v, str) and len(v) >= HEURISTIC_MIN_CHARS
    ]
    if literals:
        walk = replace(walk, texts=(*walk.texts, (node.id, max(literals, key=len))))
        return (
            _warn(walk, Code.HEURISTIC_PROMPT, node.id, f"prompt guessed from {node.class_type}"),
            [],
        )
    followed = _linked(node, lambda name: "cond" in name)
    if not followed:
        walk = _warn(
            walk, Code.PROMPT_UNRESOLVED, node.id, f"cannot read a prompt from {node.class_type}"
        )
    return walk, followed


def _finish(walk: _Walk, reach: Reachability) -> SideTrace:
    """Encoders and non-empty texts in graph order; several texts are joined. Texts that are all
    empty, or a zeroed branch, give the empty prompt."""
    encoders = tuple(sorted(walk.encoders, key=reach.rank.__getitem__))
    nonempty = tuple(
        sorted((t for t in walk.texts if t[1].strip()), key=lambda t: reach.rank[t[0]])
    )
    warnings = walk.warnings
    if len(nonempty) > 1:
        warnings = (
            *warnings,
            Warn(Code.MULTIPLE_PROMPT_SOURCES, None, f"{len(nonempty)} prompt sources joined"),
        )
    has_prompt = bool(walk.texts) or walk.zeroed
    prompt = "\n\n".join(text for _, text in nonempty) if has_prompt else None
    return SideTrace(
        prompt=prompt,
        encoders=encoders,
        guidance=walk.guidance,
        encoder_guidance=walk.encoder_guidance,
        warnings=warnings,
    )


def generated_warnings(graph: Graph, generated: Sequence[str]) -> tuple[Warn, ...]:
    """One informational warning per text generator a prompt was resolved through."""
    return tuple(
        Warn(
            Code.GENERATED_PROMPT,
            generator,
            f"rewritten at run time by {graph.nodes[generator].class_type};"
            " the prompt shown is its input",
        )
        for generator in dict.fromkeys(generated)
    )


def _encoder_text(
    graph: Graph, node: Node, fields: tuple[str, ...], generated: list[str]
) -> str | None:
    """The first non-empty text among `fields`, else the first that resolved at all."""
    resolved = [
        text
        for name in fields
        if name in node.inputs
        and (text := strings.resolve(graph, node.inputs[name], generated=generated)) is not None
    ]
    return next((t for t in resolved if t.strip()), resolved[0] if resolved else None)


def _linked(node: Node, wanted: Callable[[str], bool]) -> list[Link]:
    return [v for name, v in node.inputs.items() if isinstance(v, Link) and wanted(name)][::-1]
