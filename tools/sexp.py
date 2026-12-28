"""Minimal KiCad s-expression reader/writer.

Top-level children of a document keep their source text, so a child that is
not replaced is written back unchanged.
"""
import re

_TOK = re.compile(r'\(|\)|"(?:\\.|[^"\\])*"|[^\s()]+')


class Q(str):
    """A quoted string atom."""


def _unq(tok):
    return Q(tok[1:-1].replace('\\"', '"').replace('\\\\', '\\'))


def parse(text):
    stack = [[]]
    for m in _TOK.finditer(text):
        t = m.group()
        if t == '(':
            stack.append([])
        elif t == ')':
            node = stack.pop()
            stack[-1].append(node)
        elif t[0] == '"':
            stack[-1].append(_unq(t))
        else:
            stack[-1].append(t)
    return stack[0][0]


def _atom(a):
    if isinstance(a, Q):
        return '"' + a.replace('\\', '\\\\').replace('"', '\\"') + '"'
    if isinstance(a, float):
        s = f'{a:.6f}'.rstrip('0').rstrip('.')
        return '0' if s in ('-0', '') else s
    return str(a)


_INLINE = {'at', 'xy', 'start', 'end', 'mid', 'center', 'size', 'width',
           'layer', 'layers', 'uuid', 'net', 'type', 'fill', 'drill',
           'thickness', 'tstamp', 'offset', 'scale', 'rotate', 'xyz',
           'justify', 'hide', 'locked', 'radius', 'angle', 'color',
           'clearance', 'anchor', 'roundrect_rratio', 'length', 'pinfunction',
           'pintype', 'path', 'sheetname', 'sheetfile', 'unit', 'pin',
           'reference', 'page', 'in_bom', 'on_board', 'dnp', 'diameter',
           'exclude_from_sim', 'fields_autoplaced', 'pin_numbers',
           'pin_names', 'number', 'name', 'bold', 'italic', 'tenting',
           'front', 'back', 'net_name', 'version', 'generator',
           'generator_version', 'paper', 'solder_mask_margin', 'priority',
           'min_thickness', 'filled_areas_thickness', 'hatch', 'attr',
           'descr', 'tags', 'remove_unused_layers', 'keep_end_layers',
           'thermal_bridge_angle', 'zone_connect', 'thermal_gap',
           'thermal_bridge_width', 'die_length', 'island', 'mirror', 'lib_id',
           'embedded_fonts', 'duplicate_pad_numbers_are_jumpers', 'free',
           'tracks', 'vias', 'pads', 'copperpour', 'footprints', 'placement',
           'property_inline', 'title', 'date', 'rev', 'company', 'comment'}


def dumps(node, depth=0):
    """Serialise a node in KiCad's tab-indented layout."""
    ind = '\t' * depth
    if not isinstance(node, list):
        return ind + _atom(node)
    if not node:
        return ind + '()'
    head = node[0]
    if head == 'data':
        rows = [ind + '(data ' + _atom(node[1])] if len(node) > 1 else [ind + '(data']
        rows += [ind + '\t' + _atom(c) for c in node[2:]]
        return '\n'.join(rows) + ')'
    if head in _INLINE or all(not isinstance(c, list) for c in node):
        return ind + _flat(node)
    out = [ind + '(' + _atom(head)]
    i = 1
    while i < len(node) and not isinstance(node[i], list):
        out[0] += ' ' + _atom(node[i])
        i += 1
    if head == 'pts':
        row = []
        for c in node[i:]:
            if isinstance(c, list) and c[0] == 'xy':
                row.append(_flat(c))
            else:
                if row:
                    out.append(ind + '\t' + ' '.join(row))
                    row = []
                out.append(dumps(c, depth + 1))
        if row:
            out.append(ind + '\t' + ' '.join(row))
    else:
        for c in node[i:]:
            out.append(dumps(c, depth + 1))
    out.append(ind + ')')
    return '\n'.join(out)


def _flat(node):
    if not isinstance(node, list):
        return _atom(node)
    return '(' + ' '.join(_flat(c) for c in node) + ')'


def get(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def get1(node, key):
    for c in node:
        if isinstance(c, list) and c and c[0] == key:
            return c
    return None


class Doc:
    """A document whose top-level children keep their source text."""

    def __init__(self, text):
        self.head, self.items = self._split(text)

    @staticmethod
    def _split(text):
        m = re.match(r'\s*\((\S+)', text)
        head = m.group(1)
        items = []
        depth = 0
        start = None
        instr = False
        i = m.end()
        n = len(text)
        while i < n:
            ch = text[i]
            if instr:
                if ch == '\\':
                    i += 1
                elif ch == '"':
                    instr = False
            elif ch == '"':
                instr = True
            elif ch == '(':
                if depth == 0:
                    start = i
                depth += 1
            elif ch == ')':
                if depth == 0:
                    break
                depth -= 1
                if depth == 0:
                    src = text[start:i + 1]
                    items.append(Item(src))
            i += 1
        return head, items

    def find(self, key):
        return [it for it in self.items if it.key == key]

    def remove(self, pred):
        before = len(self.items)
        self.items = [it for it in self.items if not pred(it)]
        return before - len(self.items)

    def add(self, node, before_key=None):
        it = Item.from_node(node)
        if before_key:
            for i, x in enumerate(self.items):
                if x.key == before_key:
                    self.items.insert(i, it)
                    return it
        self.items.append(it)
        return it

    def dumps(self):
        body = '\n'.join('\t' + it.text for it in self.items)
        return f'({self.head}\n{body}\n)\n'


class Item:
    def __init__(self, text):
        self.text = text
        self.key = re.match(r'\((\S+)', text).group(1)
        self._node = None

    @classmethod
    def from_node(cls, node):
        it = cls(dumps(node, 1).lstrip('\t'))
        it._node = node
        return it

    @property
    def node(self):
        if self._node is None:
            self._node = parse(self.text)
        return self._node

    def set(self, node):
        self._node = node
        self.text = dumps(node, 1).lstrip('\t')


def load(path):
    with open(path, encoding='utf-8') as f:
        return Doc(f.read())


def save(doc, path):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(doc.dumps())
