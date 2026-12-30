"""Expand desktop themes as in Heronite's crates/themes/src/layout/components.rs.

The normal layout validator checks the result. Each expansion creates fresh
elements. Arguments only ever supply attribute values, never XML.
"""

import re
import xml.etree.ElementTree as ET
from collections import namedtuple

NAME = re.compile(r"[a-z0-9_-]{1,40}")
PARAM = "{param."
Definition = namedtuple("Definition", "node params slot")
Scope = namedtuple("Scope", "call args parent")


class _LayoutBuilder(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("layout DTDs are not allowed")


def read_layout(data, api, max_bytes, max_nodes, max_depth):
    """Read a size-checked layout and return its expanded root."""
    # Expat also recognizes BOM-less UTF-16, even after a UTF-8 decode.
    if b"\x00" in data:
        raise ValueError("layout XML must be UTF-8 without NUL bytes")
    parser = ET.XMLParser(target=_LayoutBuilder())
    root = ET.fromstring(data.decode("utf-8"), parser=parser)
    containers = [node for node in root if node.tag == "defs"]
    if not containers:
        return root
    if api < 2:
        raise ValueError("a component requires api = 2")
    if len(containers) != 1 or containers[0].attrib:
        raise ValueError("use one <defs> without attributes")
    # Check the input before the temporary tags and their whitespace disappear.
    for node in root.iter():
        if node.tag.startswith("{"):
            raise ValueError(f"<{node.tag}> is not a layout tag")
        if (node.text or "").strip() or (node.tail or "").strip():
            raise ValueError("layout elements can't hold text (use <text value=...>)")
    defs = _definitions(containers[0])
    reader = _Expansion(defs, max_bytes, max_nodes, max_depth)
    layout = reader.element(root, None, 1)
    if reader.unused:
        raise ValueError(f"component {min(reader.unused)!r} is never used")
    return layout


def _definitions(container):
    defs = {}
    for node in container:
        if node.tag != "component" or not len(node):
            raise ValueError("<defs> holds <component> elements, each with a body")
        name = node.get("id", "")
        if not NAME.fullmatch(name) or name in defs:
            raise ValueError(f"invalid or repeated component id {name!r}")
        params = {}
        required = re.findall(r"\S+", node.get("params", ""), re.ASCII)
        declared = [(key, None) for key in required]
        declared.extend((k, v) for k, v in node.items() if k not in ("id", "params"))
        for key, default in declared:
            if not NAME.fullmatch(key) or key == "component" or key in params:
                raise ValueError(f"invalid or repeated parameter {key!r} on {name!r}")
            params[key] = default
        slots = sum(1 for _ in node.iter("slot"))
        if slots > 1:
            raise ValueError(f"component {name!r} can have only one <slot/>")
        defs[name] = Definition(node, params, slots == 1)
    return defs


class _Expansion:
    def __init__(self, defs, max_bytes, max_nodes, max_depth):
        self.defs = defs
        self.unused = set(defs)
        self.remaining = max_bytes
        self.max_depth = max_depth
        self.max_nodes = max_nodes
        self.nodes = self.calls = 0

    def charge(self, size):
        self.remaining -= size
        if self.remaining < 0:
            raise ValueError("expanded layout exceeds the byte limit")

    def value(self, raw, scope):
        # Charge before joining, including arguments that only get forwarded.
        if scope is None or PARAM not in raw:
            self.charge(len(raw.encode()))
            return raw
        parts = []
        start = 0
        while (opening := raw.find(PARAM, start)) != -1:
            name = opening + len(PARAM)
            closing = raw.find("}", name)
            if closing == -1:
                raise ValueError("unfinished {param.} reference")
            key = raw[name:closing]
            if key not in scope.args:
                raise ValueError(f"unknown component parameter {key!r}")
            text, arg = raw[start:opening], scope.args[key]
            self.charge(len(text.encode()) + len(arg.encode()))
            parts.extend((text, arg))
            start = closing + 1
        self.charge(len(raw[start:].encode()))
        parts.append(raw[start:])
        return "".join(parts)

    def bind(self, node, scope):
        self.calls += 1
        if self.calls > self.max_nodes:
            raise ValueError(f"a layout may use components at most {self.max_nodes} times")
        name = node.get("component")
        if name not in self.defs:
            raise ValueError(f"unknown component {name!r}")
        definition = self.defs[name]
        outer = scope
        while outer is not None:
            if outer.call.get("component") == name:
                raise ValueError(f"recursive component {name!r}")
            outer = outer.parent
        if len(node) and not definition.slot:
            raise ValueError(f"component {name!r} has no <slot/>")
        self.charge(len(definition.params))
        args = {}
        for key, raw in node.items():
            if key == "component":
                continue
            if key not in definition.params:
                raise ValueError(f"unknown parameter {key!r} for {name!r}")
            args[key] = self.value(raw, scope)
        for key, default in definition.params.items():
            if key not in args:
                if default is None:
                    raise ValueError(f"component {name!r} needs parameter {key!r}")
                args[key] = self.value(default, None)
        self.unused.discard(name)
        return definition.node, Scope(node, args, scope)

    def element(self, node, scope, depth):
        self.nodes += 1
        if self.nodes > self.max_nodes:
            raise ValueError(f"{self.max_nodes} layout elements at most")
        self.charge(len(node.tag.encode()) + 3)
        result = ET.Element(node.tag)
        for key, raw in node.items():
            self.charge(len(key.encode()) + 4)
            result.set(key, self.value(raw, scope))
        self.children(node, scope, depth + 1, result)
        return result

    def children(self, parent, scope, depth, result):
        for node in parent:
            if depth > self.max_depth:
                raise ValueError(f"layouts may nest at most {self.max_depth} deep")
            if node.tag == "defs" and depth == 2:
                continue
            if node.tag == "use":
                body, local = self.bind(node, scope)
                self.children(body, local, depth + 1, result)
            elif node.tag == "slot":
                if scope is None or node.attrib or len(node):
                    raise ValueError("use an empty <slot/> inside a component")
                # A slot uses the parameters in scope where its contents were written.
                self.children(scope.call, scope.parent, depth + 1, result)
            else:
                result.append(self.element(node, scope, depth))
