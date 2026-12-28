"""Deterministic mechanism retrieval. Only the trusted archive builder can grant a tier."""
from collections import Counter
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
# Terms identify a mechanism across packages, without relying on a method name.
CONCEPTS = {
    "rng": "rng random normal gaussian uniforms draws mt19937 sampling 随机 抽样 采样 高斯",
    "neighbors": "neighbors neighbor neighbours nearest radius neighborhood neighbourhood adjacency mender 邻居 邻域 半径",
    "materialize": "materialize dense sparse broadcast copy buffers matrix memory 稀疏 矩阵 内存 显存 拷贝",
    "parallel": "openmp parallel threads thread oversubscription workers worker 多线程 线程 并行",
    "transport": "serialization multiprocessing payload ipc pipe pickle 序列化 进程间",
    "overlap": "overlap prefetch asynchronous initialization preparation init 初始化 重叠 预取 流水",
    "invariant": "invariant reuse cache fixed constant redundant 缓存 不变量 重复",
    "reduction": "gradient gradients autograd backward permutation sort reduction ties 梯度 归约 排序",
    "gpu": "cuda gpu kernel kernels device 显卡 内核 算子",
    "ot": "ot wasserstein sinkhorn coupling transport 最优传输",
    "storage": "disk storage reads h5ad write nfs 磁盘 读写 文件",
    "network": "tcp transfer rtt retransmissions network 网络 传输 重传",
}


def library():
    if __package__:
        from .experience import prior
    else:
        from experience import prior
    return [*_reference_library(), *prior()]


def _reference_library():
    index = HERE.parent / "references/knowledge.json"
    if not index.is_file() and HERE.name == "optimizer":
        index = HERE.parent / "knowledge.json"
    if index.is_file():
        return json.loads(index.read_text(encoding="utf8"))
    tools = HERE.parents[2] / "tools"
    if not (tools / "ao_library.py").is_file():
        raise ValueError("AO library missing. Use the full checkout or a packaged Skill.")
    sys.path.insert(0, str(tools))
    from ao_library import library as build
    return build()


def tags(text):
    text = text.lower()
    words = set(re.findall("[a-z0-9]+", text))
    return {key for key, vocab in CONCEPTS.items()
            if any((term in words if term.isascii() else term in text) for term in vocab.split())}


def search(rows, query, limit=5):
    terms = tags(query)
    tokens = set(re.findall(r"[a-z][a-z0-9]{3,}", query.lower()))
    matches = []
    for row in rows:
        text = " ".join(str(row.get(k, "")) for k in ("title", "signal", "change", "invariants"))
        if row["tier"] in ("gold", "silver"):
            text += " " + str([step for step in row["steps"] if step["decision"] != "rejected"])
        common = terms & tags(text)
        exact = tokens & set(re.findall(r"[a-z][a-z0-9]{3,}", text.lower()))
        if not common and not exact:
            continue
        score = 3*len(common) + min(4, len(exact))
        title = set(re.findall(r"[a-z][a-z0-9]{3,}", row["title"].lower()))
        score += 4*len(title & tokens)
        if row["tier"] in {"gold", "silver"}:
            score += 1
        matches.append(dict(row, matched=sorted(common | exact), score=score))
    matches.sort(key=lambda x: (-x["score"], x["id"]))
    # Keep contrary evidence available even when many positive proposals outrank it.
    counts = Counter(x["tier"] for x in rows)
    return dict(mechanisms=sorted(terms), available={"gold": 0, "silver": 0, **counts},
                leads=[m for m in matches if m["tier"] != "failure"][:limit],
                counterexamples=[m for m in matches if m["tier"] == "failure"][:limit])
