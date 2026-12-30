"""One optimizer per GPU, with optional resident lookahead for the next section."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sys
from time import time

import numpy as np
import tangram as tg
import torch

from candidate import mapper_for
from tangram.mapping_utils import adata_to_cluster_expression
from tangram.mapping_optimizer import Mapper

RUN = Path(__file__).resolve().parent
RUNS = RUN.parent
from legacy import OptimizedMapper
from worker import inputs, gene_pearson, digest

SEED = 42


def blob(array):
    array = np.ascontiguousarray(array)
    return dict(sha256=sha256(array).hexdigest(), shape=list(array.shape), dtype=str(array.dtype))


@dataclass
class Prepared:
    mapper: object
    ref_ids: tuple
    spatial_ids: tuple
    trained_genes: tuple
    all_genes: tuple
    source: np.ndarray
    target: np.ndarray
    holdout: np.ndarray
    timings: dict


def prepare(section, use_background_stream, level, implementation):
    started = time()
    ref, goal, genes, target, values, heldout = inputs(section)
    assert values is not None
    tg.pp_adatas(ref, goal, genes=genes, gene_to_lowercase=False)
    assert set(goal.uns["training_genes"]) == set(genes)
    density_source = None
    names = tuple(ref.obs_names)
    annotated_reference_rows = None
    genes_all = tuple(tg_gene_index(section))
    if level == "clusters":
        import anndata as ad
        from scipy.sparse import csr_matrix
        keys = [name.split(":", 1)[1] for name in ref.obs_names]
        keep = np.array([key in SUBCLASS for key in keys], dtype=bool)
        assert keep.any()
        raw_obs = ref.obs.loc[keep].copy()
        raw_obs["subclass"] = [SUBCLASS[key] for key,present in zip(keys,keep) if present]
        annotated_reference_rows = dict(matched=int(keep.sum()), total=len(keep))
        import pandas as pd
        full_ref = ad.AnnData(csr_matrix(values[keep]),obs=raw_obs,var=pd.DataFrame(index=genes_all))
        aggregate = adata_to_cluster_expression(full_ref, "subclass", scale=True, add_density=True)
        names = tuple(aggregate.obs["subclass"])
        density_source = aggregate.obs["cluster_density"].to_numpy()
        values = np.asarray(aggregate.X)
        src = np.asarray(aggregate[:,genes].X,dtype=np.float32)
    else:
        src = np.array(ref[:, genes].X.toarray(), dtype=np.float32)
    dst = np.array(goal[:, genes].X, dtype=np.float32)
    density = goal.obs["uniform_density"].to_numpy()
    cpu_done = time()
    with torch.cuda.device(0):
        stream = torch.cuda.Stream(device=0) if use_background_stream else torch.cuda.current_stream(0)
        with torch.cuda.stream(stream):
            if implementation == "official":
                mapper_type = Mapper
            elif implementation == "legacy":
                mapper_type = OptimizedMapper
            elif level == "clusters":
                from cluster_mapper import ClusterMapper
                mapper_type = ClusterMapper
            else:
                mapper_type = mapper_for("adam_addmm")
            mapper = mapper_type(src,dst,d=density,d_source=density_source,lambda_g1=1,lambda_d=1,
                                 random_state=SEED,device="cuda:0")
        stream.synchronize()
    resident = time()
    print(json.dumps(dict(event="resident", section=section, started=started, cpu_done=cpu_done,
                          resident=resident, mib_allocated=round(torch.cuda.memory_allocated()/2**20,1))),
          flush=True)
    if implementation == "prefetch": assert mapper._supported(None)
    return Prepared(mapper,names,tuple(goal.obs_names),tuple(genes),genes_all,values,
                    target, heldout, dict(prepare_start=started, cpu_ready=cpu_done, resident=resident,
                                          annotated_reference_rows=annotated_reference_rows))


def tg_gene_index(section):
    import anndata as ad
    backed = ad.read_h5ad(RUNS/"tangram-abca1-full-Vc5liI"/"inputs"/f"{section}.h5ad", backed="r")
    try:
        return backed.var_names.copy()
    finally:
        backed.file.close()


def execute(section, data, epochs):
    stream = torch.cuda.current_stream()
    for name in ("S", "G", "S_train", "G_train", "S_val", "G_val", "M", "d"):
        getattr(data.mapper, name).record_stream(stream)
    if data.mapper.source_density_enabled:
        data.mapper.d_source.record_stream(stream)
    started = time()
    print(json.dumps(dict(event="train_start",section=section,ts=started)), flush=True)
    mapping, history = data.mapper.train(num_epochs=epochs, learning_rate=0.1, print_each=100)
    finished = time()
    print(json.dumps(dict(event="train_end",section=section,ts=finished)), flush=True)
    projected = mapping.T @ data.source
    assert np.isfinite(mapping).all() and mapping.min() >= 0
    assert np.max(np.abs(mapping.sum(axis=1, dtype=np.float64)-1)) < 1e-5
    assert np.isfinite(projected).all()
    check = dict(mapping=blob(mapping),projection=blob(projected),
                 history={key:blob(value) for key,value in history.items()},
                 ref_ids=digest(data.ref_ids), spatial_ids=digest(data.spatial_ids),
                 train_gene_ids=digest(data.trained_genes), projected_gene_ids=digest(data.all_genes))
    # Only normalize NaN sign for disabled 0/0 diagnostics. Numeric outputs remain byte-exact.
    for field in ("entropy_reg","vg_reg"):
        assert np.isnan(history[field]).all() and len(history[field]) == epochs
        check["history"][field] = {"nan_count":epochs}
    assert projected.shape == (len(data.spatial_ids),1122)
    assert len(history["total_loss"]) == epochs and np.isfinite(history["total_loss"]).all()
    pearson = gene_pearson(data.target[:,data.holdout],projected[:,data.holdout])
    heldout = float(np.nanmedian(pearson))
    check["heldout_r"] = heldout
    return dict(section=section,epochs=epochs,ref_cells=len(data.ref_ids),target_cells=len(data.spatial_ids),
                train_start=started,train_end=finished,completed=time(),fingerprint=check,**data.timings)


def load_cpu_gpu_queue(pool, sections, epochs, prefetch, level, implementation):
    current = prepare(sections[0],False,level,implementation)
    jobs = []
    waits = []
    for i, key in enumerate(sections):
        next_key = sections[i+1] if i+1<len(sections) else None
        future = (pool.submit(prepare,next_key,True,level,implementation)
                  if next_key and prefetch else None)
        recorded = execute(key,current,epochs)
        jobs.append(recorded)
        print(json.dumps(dict(event="verified_local",section=key,train_s=recorded["train_end"]-recorded["train_start"])),flush=True)
        tmp=OUT.with_suffix(".tmp")
        tmp.write_text(json.dumps(jobs))
        tmp.replace(OUT.with_suffix(".partial"))
        del current
        torch.cuda.empty_cache()
        if next_key:
            current = future.result() if future else prepare(next_key,False,level,implementation)
            waits.append(max(0,time()-recorded["completed"]))
    assert all(a["train_end"] <= b["train_start"] for a,b in zip(jobs,jobs[1:]))
    return jobs,waits


def main():
    global SUBCLASS
    ap=argparse.ArgumentParser()
    ap.add_argument("level",choices=("cells","clusters"))
    ap.add_argument("mode",choices=("legacy","prefetch","official"))
    ap.add_argument("output",type=Path)
    ap.add_argument("sections",nargs="+")
    ap.add_argument("--epochs",type=int,default=1000)
    args=ap.parse_args()
    global OUT
    OUT=args.output
    if args.level=="clusters":
        SUBCLASS=json.loads((RUN/"subclasses.json").read_text())["cell_label_to_subclass"]
    torch.cuda.set_device(0)
    torch.backends.cuda.matmul.allow_tf32=False
    torch.cuda.reset_peak_memory_stats()
    with ThreadPoolExecutor(max_workers=1) as pool:
        records,waits = load_cpu_gpu_queue(pool,args.sections,args.epochs,args.mode=="prefetch",
                                           args.level,args.mode)
    data=dict(jobs=records,gaps_after_completed=waits,
              peak_allocated_gib=torch.cuda.max_memory_allocated()/2**30)
    args.output.write_text(json.dumps(data,indent=2)+"\n")


if __name__=="__main__":
    main()
