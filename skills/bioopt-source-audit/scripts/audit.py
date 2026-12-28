#!/usr/bin/env python3
"""Inventory source without importing it. Check a separate, editable review ledger."""
import argparse
from collections import Counter
import ast
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tokenize

SKIP = {".git", ".hg", ".svn", "__pycache__", ".venv", "node_modules"}
PYTHON = {".py", ".pyw", ".pyi"}
MANUAL = set((".r .rmd .jl .cu .cuh .c .cpp .cc .cxx .h .hpp .pyx .pxd .rs .sh "
              ".bash .bat .ps1 .cmd .pl .m .java .js .ts .go .f .f90 .nf .smk .scala .lua .rb").split())
HINTS = {
    "copy": "clone copy deepcopy contiguous astype tensor",
    "materialize": "toarray todense stack cat concatenate repeat tile",
    "transfer/sync": "cpu cuda to numpy item tolist synchronize",
    "io": "open load save read_h5ad write_h5ad read_csv to_csv",
    "compute": "matmul mm addmm einsum dot softmax backward",
}
HINTS = {op: label for label, ops in HINTS.items() for op in ops.split()}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def source(raw, suffix):
    if suffix != ".ipynb":
        encoding = tokenize.detect_encoding(io.BytesIO(raw).readline)[0]
        return raw.decode(encoding), []
    book = json.loads(raw)
    language = book.get("metadata", {}).get("language_info", {}).get("name", "python")
    if not language.lower().startswith("python"):
        raise ValueError(f"notebook language {language}")
    lines, manual = [], []
    for i, cell in enumerate(book["cells"], 1):
        if cell["cell_type"] != "code":
            continue
        lines.append(f"# cell {i}")
        code = "".join(cell["source"]).splitlines()
        # Preserve line numbers. Cell magics can change the language of the entire cell.
        if any(s.lstrip().startswith("%%") for s in code):
            raise ValueError(f"cell magic in cell {i}")
        for line in code:
            if line.startswith(("!", "%")):
                manual.append(len(lines) + 1)
                line = "# " + line
            lines.append(line)
    return "\n".join(lines), manual


def dotted(expr):
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute):
        return dotted(expr.value) + "." + expr.attr
    return "?"


class Index(ast.NodeVisitor):
    """Collect one lexical scope at a time, retaining uncertain calls as text."""

    def __init__(self, path, module, package, tree, nlines):
        self.path, self.module, self.package = path, module, package
        self.rows, self.parents, self.imports, self.bound = {}, {}, {}, {}
        self.assignments = {}
        self.key, self.depth = None, 0
        self.enter(tree, "<module>", "module", nlines)

    def enter(self, node, name, kind, end=None):
        parent, depth = self.key, self.depth
        prefix = self.rows[parent]["name"] + "." if parent and self.parents[parent] else ""
        start = min([getattr(node, "lineno", 1)] + [d.lineno for d in getattr(node, "decorator_list", [])])
        key = f"{self.path}:{start}:{getattr(node, 'col_offset', 0)}:{prefix}{name}"
        self.rows[key] = dict(name=prefix + name, kind=kind, file=self.path, start=start,
                              end=end or getattr(node, "end_lineno", 1), calls=[], callers=[], hints=[])
        self.parents[key], self.imports[key], self.bound[key] = parent, {}, set()
        self.assignments[key] = {}
        self.key, self.depth = key, 0
        if hasattr(node, "args"):
            args = node.args
            params = args.posonlyargs + args.args + args.kwonlyargs + [args.vararg, args.kwarg]
            self.bound[key].update(a.arg for a in params if a)
            if parent and self.rows[parent]["kind"] == "class" and params[0] and params[0].arg in {"self", "cls"}:
                self.bound[key].discard(params[0].arg)
        if kind == "lambda":
            self.visit(node.body)
        else:
            for stmt in node.body:
                self.visit(stmt)
        self.key, self.depth = parent, depth

    def visit_FunctionDef(self, node):
        # Defaults and decorators execute in the defining scope.
        for expr in node.decorator_list + node.args.defaults + node.args.kw_defaults:
            if expr:
                self.visit(expr)
        self.enter(node, node.name, "async" if isinstance(node, ast.AsyncFunctionDef) else "def")

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node):
        for expr in node.args.defaults + node.args.kw_defaults:
            if expr:
                self.visit(expr)
        self.enter(node, "<lambda>", "lambda")

    def visit_ClassDef(self, node):
        for expr in node.decorator_list + node.bases + node.keywords:
            self.visit(expr)
        self.enter(node, node.name, "class")

    def visit_Assign(self, node):
        if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Call):
            name = node.targets[0].id
            if name not in self.bound[self.key]:
                self.assignments[self.key][name] = (dotted(node.value.func), node.lineno)
                self.bound[self.key].add(name)
                self.visit(node.value)
                return
        self.generic_visit(node)

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.assignments[self.key].pop(node.id, None)
            self.bound[self.key].add(node.id)

    def visit_Import(self, node):
        for a in node.names:
            first = a.name.split(".")[0]
            self.imports[self.key][a.asname or first] = a.name if a.asname else first

    def visit_ImportFrom(self, node):
        prefix = []
        if node.level:
            prefix = self.package.split(".")
            prefix = prefix[:max(0, len(prefix) - node.level + 1)]
        for a in node.names:
            self.imports[self.key][a.asname or a.name] = ".".join(
                filter(None, [*prefix, node.module, a.name]))

    def visit_For(self, node):
        self.depth += 1
        self.generic_visit(node)
        self.depth -= 1

    visit_AsyncFor = visit_While = visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = visit_For

    def visit_Call(self, node):
        name = dotted(node.func)
        self.rows[self.key]["calls"].append(dict(line=node.lineno, expr=name, loop=self.depth))
        hint = HINTS.get(name.split(".")[-1])
        if hint:
            self.rows[self.key]["hints"].append([node.lineno, hint, name])
        self.generic_visit(node)

    def visit_BinOp(self, node):
        if isinstance(node.op, ast.MatMult):
            self.rows[self.key]["hints"].append([node.lineno, "compute", "@"])
        self.generic_visit(node)

    def resolve(self, key, expr, symbols):
        first, _, rest = expr.partition(".")
        if first == "?":
            return None
        scope = key
        while scope:
            row = self.rows[scope]
            if row["kind"] == "class" and scope != key:
                if first in {"self", "cls"} and rest:
                    return symbols.get(f"{self.module}.{row['name']}.{rest}")
                scope = self.parents[scope]
                continue
            if first in self.bound[scope]:
                return None
            if first in self.imports[scope]:
                return symbols.get(self.imports[scope][first] + expr[len(first):])
            prefix = self.module if row["kind"] == "module" else f"{self.module}.{row['name']}"
            if f"{prefix}.{first}" in symbols:
                return symbols.get(f"{prefix}.{expr}")
            scope = self.parents[scope]
        return None


def inventory(root):
    files, units, indexes, symbols = {}, {}, [], {}
    def fail(error):
        raise error
    root_package = (root / "__init__.py").is_file()
    for base, dirs, names in os.walk(root, onerror=fail):
        for name in sorted(dirs):
            p = Path(base) / name
            if p.is_symlink() or name in SKIP:
                dirs.remove(name)
                files[p.relative_to(root).as_posix()] = {"status": "symlink" if p.is_symlink() else "excluded"}
        dirs.sort()
        for name in sorted(names):
            p = Path(base) / name
            path = p.relative_to(root).as_posix()
            ext = p.suffix.lower()
            if p.is_symlink() or not p.is_file():
                files[path] = {"status": "symlink" if p.is_symlink() else "special"}
                continue
            python = ext in PYTHON or ext == ".ipynb"
            manual = ext in MANUAL or name in {"Snakefile", "Makefile", "Rakefile"}
            if not (python or manual):
                if ext and not (p.stat().st_mode & 0o111):
                    files[path] = {"status": "other"}
                    continue
                with p.open("rb") as stream:
                    head = stream.read(160).split(b"\n")[0]
                if head.startswith(b"#!"):
                    python = b"python" in head
                    manual = not python
                else:
                    files[path] = {"status": "other"}
                    continue
            raw = p.read_bytes()
            record = files[path] = dict(sha256=hashlib.sha256(raw).hexdigest(), status="manual")
            if not python:
                continue
            try:
                code, magics = source(raw, ext)
                tree = ast.parse(code, filename=path)
                parts = list(Path(path).with_suffix("").parts)
                if root_package:
                    parts.insert(0, root.name)
                elif parts[0] == "src" and len(parts) > 1:
                    parts.pop(0)
                package = ".".join(parts[:-1])
                module = package if parts[-1] == "__init__" else ".".join(parts)
                index = Index(path, module, package, tree, len(code.splitlines()))
            except (SyntaxError, ValueError, LookupError, TypeError, AttributeError, RecursionError) as error:
                record.update(status="error", reason=str(error))
                continue
            record.update(status="indexed", manual_lines=magics)
            indexes.append(index)
            units.update(index.rows)
            for key, row in index.rows.items():
                if row["kind"] not in {"module", "lambda"}:
                    name = f"{module}.{row['name']}"
                    symbols[name] = None if name in symbols else key
    classes = {name for name, key in symbols.items() if key and units[key]["kind"] == "class"}
    class_names = {symbols[name]: name for name in classes}
    for index in indexes:
        for key, row in index.rows.items():
            for call in row["calls"]:
                target = index.resolve(key, call["expr"], symbols)
                # Only infer direct, singly assigned constructors in this scope.
                obj, _, method = call["expr"].partition(".")
                binding = index.assignments[key].get(obj)
                if binding and method and "." not in method and call["line"] > binding[1]:
                    constructor = index.resolve(key, binding[0], symbols)
                    if constructor in class_names:
                        target = symbols.get(f"{class_names[constructor]}.{method}")
                if target:
                    call["target"] = target
                    units[target]["callers"].append([key, call["line"]])
    return dict(files=files, units=units)


REVIEW = ("logic", "flow", "decision", "reason")
PILOT = ("change", "invariants", "test")


def check(data, reviews):
    if set(reviews) != set(data["units"]):
        raise ValueError("review IDs differ from inventory")
    todo = []
    for key, item in reviews.items():
        unit = data["units"][key]
        needs_manual = unit["kind"] == "module" and data["files"][unit["file"]].get("manual_lines")
        fields = REVIEW + (PILOT if item.get("decision") == "candidate" else ())
        if needs_manual:
            fields += ("manual_lines_review",)
        if (item.get("decision") not in {"candidate", "keep", "off-path", "covered", "uncertain"}
                or any(not isinstance(item.get(f), str) or not item[f].strip() for f in fields)):
            todo.append(key)
    gaps = [p for p, f in data["files"].items()
            if f["status"] in {"manual", "error", "symlink", "special"}]
    return todo, gaps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    scan = sub.add_parser("scan")
    scan.add_argument("root", type=Path)
    scan.add_argument("out", type=Path)
    sub.add_parser("check").add_argument("out", type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    if args.action == "scan":
        root = args.root.resolve(strict=True)
        if not root.is_dir() or out.is_relative_to(root):
            raise ValueError("choose a directory root and a fresh output outside it")
        data = inventory(root)
        reviews = {k: dict.fromkeys(REVIEW, "") for k in data["units"]}
        for key, row in data["units"].items():
            if row["kind"] == "module" and data["files"][row["file"]].get("manual_lines"):
                reviews[key]["manual_lines_review"] = ""
        out.mkdir(parents=True, exist_ok=False)
        write_json(out / "inventory.json", dict(root=str(root), **data))
        write_json(out / "reviews.json", reviews)
    else:
        data = read_json(out / "inventory.json")
        root = Path(data.pop("root"))
        if not root.is_dir() or inventory(root) != data:
            raise ValueError("source or index changed, scan into a fresh directory and reconcile reviews")
        reviews = read_json(out / "reviews.json")
    todo, gaps = check(data, reviews)
    units = data["units"]
    pending = set(todo)
    filled = {k: v["decision"] for k, v in reviews.items() if k not in pending}
    summary = dict(
        indexed_files=sum(f["status"] == "indexed" for f in data["files"].values()),
        file_status=Counter(f["status"] for f in data["files"].values()),
        functions=sum(u["kind"] in {"def", "async", "lambda"} for u in units.values()),
        linked_calls=sum(len(u["callers"]) for u in units.values()),
        units=len(units), filled=len(filled), pending=len(todo), next=todo[:8],
        manual_or_error=gaps,
        notebook_directives={p: f["manual_lines"] for p, f in data["files"].items()
                             if f.get("manual_lines")},
        decisions=Counter(filled.values()),
        candidates=[k for k, decision in filled.items() if decision == "candidate"],
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return int(args.action == "check" and bool(todo or gaps or not units))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        sys.exit(f"audit: {exc}")
