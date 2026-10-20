"""Text encoders, VAE, latent source and input images."""

import re
from collections import deque
from collections.abc import Sequence

from comfylens.extract.normalize import model_stem
from comfylens.extract.registry import REGISTRY, Entry, Role, role_of
from comfylens.extract.samplers import StageTrace, first_link
from comfylens.extract.switches import follow, through_switches
from comfylens.extract.types import InputImage
from comfylens.extract.values import as_int, as_str, read_str
from comfylens.graph import Graph, Node, Reachability, input_link, input_literal, upstream

_SHA256 = re.compile(r"[0-9a-fA-F]{64}")


def text_encoders(graph: Graph, encoder_ids: Sequence[str]) -> tuple[tuple[str, ...], str | None]:
    """Clip file stems and clip type, walking each encoder's `clip` input to its loader.

    LoRA nodes (and anything else with a `clip` input) pass CLIP through.
    """
    loaders = [loader for i in encoder_ids if (loader := _clip_loader(graph, i)) is not None]
    names = [
        model_stem(value)
        for node, entry in loaders
        for name in entry.names
        if (value := as_str(input_literal(node, name)))
    ]
    clip_type = next(
        (t for node, entry in loaders if (t := read_str(node, entry, "clip_type"))), None
    )
    return tuple(dict.fromkeys(names)), clip_type


def _clip_loader(graph: Graph, encoder_id: str) -> tuple[Node, Entry] | None:
    """The CLIP or checkpoint loader an encoder's `clip` input comes from."""
    link = input_link(graph.nodes[encoder_id], "clip")
    return next(
        (
            (node, entry)
            for node in follow(graph, link, "clip")
            if (entry := REGISTRY.get(node.class_type)) is not None
            and (
                entry.role is Role.CLIP_LOADER
                or (entry.role is Role.MODEL_LOADER and entry.kind == "ckpt")
            )
        ),
        None,
    )


def vae(graph: Graph, reach: Reachability) -> str | None:
    """The VAE of the decode node nearest an output, else any reachable VAELoader.

    Nodes with a `vae` input (rgthree Context, ...) pass the VAE through.
    """
    for output in reach.outputs:
        decode = _nearest(graph, output, Role.VAE_DECODE)
        link = input_link(decode, "vae") if decode else None
        for source in follow(graph, link, "vae"):
            entry = REGISTRY.get(source.class_type)
            if entry and entry.role in (Role.VAE_LOADER, Role.MODEL_LOADER):
                value = as_str(input_literal(source, entry.names[0]))
                return model_stem(value) if value else None
    for node_id in reach.order:
        node = graph.nodes[node_id]
        if role_of(node.class_type) is Role.VAE_LOADER:
            value = as_str(input_literal(node, REGISTRY[node.class_type].names[0]))
            if value:
                return model_stem(value)
    return None


def latent(graph: Graph, primary: StageTrace | None) -> tuple[str | None, int | None]:
    """The class feeding the primary stage's latent input, and its batch size if any."""
    link = through_switches(graph, first_link(primary, "latent")) if primary else None
    source = graph.nodes.get(link.src) if link else None
    if source is None:
        return None, None
    return source.class_type, as_int(input_literal(source, "batch_size"))


def input_images(graph: Graph, reach: Reachability) -> tuple[InputImage, ...]:
    nodes = (graph.nodes[node_id] for node_id in reach.order)
    return tuple(_input_image(n) for n in nodes if role_of(n.class_type) is Role.IMAGE_INPUT)


def _input_image(node: Node) -> InputImage:
    # LoadImage's is_changed holds the SHA-256 of the input file.
    changed = node.extra.get("is_changed")
    first = changed[0] if isinstance(changed, list) and changed else None
    sha256 = first.lower() if isinstance(first, str) and _SHA256.fullmatch(first) else None
    return InputImage(node.id, read_str(node, REGISTRY[node.class_type], "filename"), sha256)


def _nearest(graph: Graph, start: str, role: Role) -> Node | None:
    seen = {start}
    queue = deque([start])
    while queue:
        for link in upstream(graph, queue.popleft()):
            if link.src in seen:
                continue
            seen.add(link.src)
            node = graph.nodes[link.src]
            if role_of(node.class_type) is role:
                return node
            queue.append(link.src)
    return None
