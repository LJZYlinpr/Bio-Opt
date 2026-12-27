"""Specialization of the pinned Tangram Mapper for tested cells-mode coefficients."""

import math

import torch
from torch.nn import functional as F
from tangram.mapping_optimizer import Mapper as UpstreamMapper


class PrunedMapper(UpstreamMapper):
    """Omit only zero-weight terms and transfer the complete history in one batch."""

    fuse_density_and_adam = False
    exact_adam = False
    reorient_gradient = False
    fused_backward_addmm = False

    def _supported(self, val_each):
        unused = (
            self.lambda_g2, self.lambda_r, self.lambda_l1, self.lambda_l2,
            self.lambda_neighborhood_g1, self.lambda_ct_islands,
            self.lambda_getis_ord, self.lambda_geary, self.lambda_moran,
        )
        return (val_each is None and self.target_density_enabled and
                not self.source_density_enabled and self.lambda_g1 == self.lambda_d == 1
                and all(weight == 0 for weight in unused))

    def train(self, num_epochs, learning_rate=0.1, print_each=100, val_each=None):
        if not self._supported(val_each):
            return super().train(num_epochs, learning_rate, print_each, val_each)
        if self.random_state:
            torch.manual_seed(seed=self.random_state)
        fused = self.fuse_density_and_adam
        design = self.S_train
        if fused:
            uniform_source = design.new_full((len(design), 1), 1.0 / len(design))
            design = torch.cat((design, uniform_source), dim=1)
        adam_options = {"fused": True} if fused else {}
        if self.exact_adam:
            from adam_exact import ExactAdam
            optimizer = ExactAdam([self.M], lr=learning_rate)
        else:
            optimizer = torch.optim.Adam([self.M], lr=learning_rate, **adam_options)
        scores = []
        for epoch in range(num_epochs):
            weights = F.softmax(self.M, dim=1)
            if self.fused_backward_addmm:
                predicted, mass = ProjectionDensity.apply(weights, design)
            elif self.reorient_gradient:
                predicted = Projection.apply(weights, design)
            else:
                predicted = torch.matmul(weights.t(), design)
            if fused:
                density = predicted[:, -1]
                predicted = predicted[:, :-1]
            elif self.fused_backward_addmm:
                density = mass / self.M.shape[0]
            else:
                density = weights.sum(dim=0) / self.M.shape[0]
            gene_score = F.cosine_similarity(predicted, self.G_train, dim=0).mean()
            density_penalty = self._density_criterion(density.log(), self.d)
            loss = -gene_score + density_penalty
            scores.append(torch.stack((loss.detach(), gene_score.detach(), density_penalty.detach())))
            if print_each and epoch % print_each == 0:
                gene, density_kl = scores[-1][1:].tolist()
                print(f"Gene-voxel score: {gene:.3f}, Cell densities reg: {density_kl:.3f}",
                      flush=True)
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()

        with torch.no_grad():
            output = F.softmax(self.M, dim=1).cpu().numpy()
            total, gene, kl = torch.stack(scores).cpu().numpy().T
        history = dict(total_loss=list(total), main_loss=gene.tolist(),
                       vg_reg=[math.nan] * num_epochs, kl_reg=kl.tolist(),
                       entropy_reg=[math.nan] * num_epochs, val_total_loss=[],
                       val_gene_sim=[], val_sp_sparsity_weighted_sim=[], val_entropy=[])
        return output, history


class FusedMapper(PrunedMapper):
    """Also fuse density into the expression GEMM and use PyTorch fused Adam."""

    fuse_density_and_adam = True


class ExactAdamMapper(PrunedMapper):
    exact_adam = True


class Projection(torch.autograd.Function):
    @staticmethod
    def forward(ctx, weights, reference):
        assert not reference.requires_grad
        ctx.save_for_backward(reference)
        return weights.T @ reference

    @staticmethod
    def backward(ctx, gradient):
        reference, = ctx.saved_tensors
        return reference @ gradient.T, None


class ExactAdamRowMajorMapper(ExactAdamMapper):
    reorient_gradient = True


class ProjectionDensity(torch.autograd.Function):
    @staticmethod
    def forward(ctx, weights, reference):
        assert not reference.requires_grad
        ctx.save_for_backward(reference)
        return weights.T @ reference, weights.sum(dim=0)

    @staticmethod
    def backward(ctx, gradient, density_gradient):
        reference, = ctx.saved_tensors
        return torch.addmm(density_gradient, reference, gradient.T), None


class ExactAdamAddmmMapper(ExactAdamMapper):
    fused_backward_addmm = True


def mapper_for(arm):
    return {"pruned": PrunedMapper, "fused": FusedMapper, "adam_exact": ExactAdamMapper,
            "adam_row_major": ExactAdamRowMajorMapper,
            "adam_addmm": ExactAdamAddmmMapper}[arm]
