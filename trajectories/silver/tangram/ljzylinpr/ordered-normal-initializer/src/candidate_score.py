"""Cells-only specialization. The generic Tangram implementation remains untouched."""
import torch
from candidate import ExactAdamAddmmMapper, ProjectionDensity
from adam_exact import ExactAdam
from torch.nn import functional as F
import math


def unit_columns(x):
    # Keep the norm clone and no-grad clamp used by the baseline, including its backward.
    n = torch.linalg.vector_norm(x, 2, dim=0, keepdim=True).clone()
    with torch.no_grad():
        n.clamp_min_(1e-8)
    return x / n


def score(pred, target, cached):
    if cached is None:
        return F.cosine_similarity(pred, target, dim=0).mean()
    return (unit_columns(pred) * cached).sum(dim=0).mean()


class AuditMapper(ExactAdamAddmmMapper):
    cache = False
    share = False
    release = False

    def __init__(self, S, G, **opts):
        # Restricted to the frozen run configuration. No mutation of S or G.
        if not (self.share and set(opts) == {"d","d_source","lambda_g1","lambda_d","random_state","device"}
                and opts["d"] is not None and opts["d_source"] is None and opts["lambda_g1"] == opts["lambda_d"] == 1
                and opts["random_state"] == 42 and opts["device"] == "cuda:0"):
            return super().__init__(S, G, **opts)
        import numpy as np
        self.device, self.random_state = opts["device"], opts["random_state"]
        self.S = self.S_train = self.S_val = torch.tensor(S, device=self.device, dtype=torch.float32)
        self.G = self.G_train = self.G_val = torch.tensor(G, device=self.device, dtype=torch.float32)
        self.lambda_d = self.lambda_g1 = 1
        self.lambda_g2 = self.lambda_r = self.lambda_l1 = self.lambda_l2 = 0
        self.lambda_neighborhood_g1 = self.lambda_ct_islands = 0
        self.lambda_getis_ord = self.lambda_geary = self.lambda_moran = 0
        self.voxel_weights = self.neighborhood_filter = self.ct_encode = self.spatial_weights = None
        self.getis_ord_G_star_ref = self.moran_I_ref = self.gearys_C_ref = None
        self.target_density_enabled, self.source_density_enabled = True, False
        self.d = torch.tensor(opts["d"], device=self.device, dtype=torch.float32)
        self._density_criterion = torch.nn.KLDivLoss(reduction="sum")
        np.random.seed(self.random_state)
        self.M = torch.tensor(np.random.normal(0,1,(len(S),len(G))), device=self.device,
                              dtype=torch.float32, requires_grad=True)
        self.shared = True

    def train(self, num_epochs, learning_rate=0.1, print_each=100, val_each=None):
        if not self._supported(val_each) or not (self.cache or self.release):
            return super().train(num_epochs, learning_rate, print_each, val_each)
        if self.random_state:
            torch.manual_seed(seed=self.random_state)
        optimizer = ExactAdam([self.M], lr=learning_rate)
        assert not self.G_train.requires_grad
        assert self.G_train.stride(0)==1 and self.G_train.stride(1)==len(self.G_train)
        target = unit_columns(self.G_train).contiguous() if self.cache else None
        scores = []
        for epoch in range(num_epochs):
            weights = F.softmax(self.M, dim=1)
            predicted, mass = ProjectionDensity.apply(weights, self.S_train)
            density = mass / self.M.shape[0]
            gene = fused.score(predicted, self.G_train, target)
            kl = self._density_criterion(density.log(), self.d)
            loss = -gene + kl
            scores.append(torch.stack((loss.detach(), gene.detach(), kl.detach())))
            if print_each and epoch % print_each == 0:
                a,b = scores[-1][1:].tolist()
                print(f"Gene-voxel score: {a:.3f}, Cell densities reg: {b:.3f}",flush=True)
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            if self.release:
                del weights, predicted, mass, density, gene, kl, loss
                if epoch+1 < num_epochs:
                    optimizer.zero_grad()
        with torch.no_grad():
            out = F.softmax(self.M, dim=1).cpu().numpy()
            total, gene, kl = torch.stack(scores).cpu().numpy().T
        return out, dict(total_loss=list(total), main_loss=gene.tolist(),
            vg_reg=[math.nan]*num_epochs, kl_reg=kl.tolist(), entropy_reg=[math.nan]*num_epochs,
            val_total_loss=[],val_gene_sim=[],val_sp_sparsity_weighted_sim=[],val_entropy=[])


def choose(arm):
    if arm == 'base':
        return ExactAdamAddmmMapper
    flags=arm.split('+')
    assert set(flags) <= {'share','cache','release'}
    return type('CellsMapper', (AuditMapper,), {k:True for k in flags})
