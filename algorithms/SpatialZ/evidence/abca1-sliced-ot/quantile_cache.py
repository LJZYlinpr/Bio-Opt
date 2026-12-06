"""Cache exact uniform quantile maps in the frozen SpatialZ/POT scope."""

from functools import wraps

import numpy as np
import ot.lp
from ot.backend import get_backend
import torch


def lookup(nx, q, cumulative, n):
    idx = nx.searchsorted(cumulative.T.contiguous(), q.T.contiguous()).T
    return nx.clip(idx, 0, n - 1)


def build(nx, u, v, u_weights, v_weights):
    n, m = u.shape[0], v.shape[0]
    assert torch.equal(u_weights, nx.full(n, 1.0 / n, type_as=u)), "Source weights are not uniform"
    assert torch.equal(v_weights, nx.full(m, 1.0 / m, type_as=v)), "Target weights are not uniform"
    u_full = nx.repeat(u_weights[..., None], u.shape[-1], -1)
    v_full = nx.repeat(v_weights[..., None], v.shape[-1], -1)
    # Permuting uniform values gives the original weight arrays exactly.
    cu = nx.cumsum(u_full, 0)
    cv = nx.cumsum(v_full, 0)
    q = nx.sort(nx.concatenate((cu, cv), 0), 0)
    idx_u, idx_v = lookup(nx, q, cu, n), lookup(nx, q, cv, m)
    padded = nx.zero_pad(q, pad_width=[(1, 0)] + [(0, 0)] * (q.ndim - 1))
    delta = padded[1:, ...] - padded[:-1, ...]
    return idx_u, idx_v, delta


def exact_bits(left, right):
    a = left.detach().cpu().contiguous().numpy()
    b = right.detach().cpu().contiguous().numpy()
    return a.shape == b.shape and a.dtype == b.dtype and np.array_equal(a.view(np.uint8), b.view(np.uint8))


def add_cache(audit=False, direct_sort=False, shared_plan=False):
    original = ot.lp.wasserstein_1d
    tables = {}
    stats = dict(plan_builds=0, plan_hits=0, comparisons=[], plan_storage_bytes=0, column_checks=[])

    def cached(u, v, u_weights, v_weights, p, require_sort):
        assert p == 2 and require_sort
        assert u.ndim == v.ndim == 2 and u.shape[1] == v.shape[1]
        assert u.dtype == v.dtype == torch.float32 and u.is_cuda and u.device == v.device
        assert u_weights.ndim == v_weights.ndim == 1 and not u_weights.requires_grad and not v_weights.requires_grad
        assert len(u_weights) == len(u) and len(v_weights) == len(v)
        nx = get_backend(u, v, u_weights, v_weights)
        key = (tuple(u.shape), tuple(v.shape), u.device, u.dtype)
        if key not in tables:
            plan = build(nx, u, v, u_weights, v_weights)
            if shared_plan:
                shared = []
                for table in plan:
                    first = table[:, :1].contiguous().clone()
                    view = first.expand_as(table)
                    assert torch.equal(table, view), "Quantile map differs by projection direction"
                    shared.append(view)
                    stats["column_checks"].append(dict(rows=table.shape[0], projections=table.shape[1], exact=True))
                plan = tuple(shared)
            tables[key] = plan
            stats["plan_storage_bytes"] += sum(t.untyped_storage().nbytes() for t in plan)
            stats["plan_builds"] += 1
        else:
            stats["plan_hits"] += 1
        idx_u, idx_v, delta = tables[key]
        if direct_sort:
            u_sorted = nx.sort(u, 0).contiguous()
            v_sorted = nx.sort(v, 0).contiguous()
        else:
            u_sorted = nx.take_along_axis(u, nx.argsort(u, 0), 0)
            v_sorted = nx.take_along_axis(v, nx.argsort(v, 0), 0)
        uq = nx.take_along_axis(u_sorted, idx_u, 0)
        vq = nx.take_along_axis(v_sorted, idx_v, 0)
        return nx.sum(delta * nx.power(nx.abs(uq - vq), p), axis=0)

    @wraps(original)
    def replacement(u_values, v_values, u_weights=None, v_weights=None, p=1, require_sort=True):
        u, v = u_values, v_values
        kw = dict(u_weights=u_weights, v_weights=v_weights, p=p, require_sort=require_sort)
        if audit and len(stats["comparisons"]) < 4:
            base = original(u, v, **kw)
            alternative = cached(u, v, **kw)
            expected = torch.autograd.grad(base.sum(), u, retain_graph=True)[0]
            actual = torch.autograd.grad(alternative.sum(), u, retain_graph=True)[0]
            row = dict(source_rows=len(u), reference_rows=len(v), projection_count=u.shape[1],
                       loss_exact=exact_bits(base, alternative), gradient_exact=exact_bits(expected, actual))
            stats["comparisons"].append(row)
            assert row["loss_exact"] and row["gradient_exact"], row
            return alternative
        return cached(u, v, **kw)

    ot.lp.wasserstein_1d = replacement
    return stats
