"""Keep the pinned Tangram workload and bypass inactive loss branches."""

import argparse
import logging
from pathlib import Path
import sys

import torch
import torch.nn.functional as F


ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parent / "tangram-abca1-full-Vc5liI"
UPSTREAM = ROOT.parent / "tangram-setup" / "upstream"
sys.path.insert(0, str(UPSTREAM))
sys.path.insert(0, str(SOURCE / "scripts"))
from tangram import mapping_optimizer
import run_section


class OptimizedMapper(mapping_optimizer.Mapper):
    def train(self, num_epochs, learning_rate=0.1, print_each=100, val_each=None):
        supported = (
            self.lambda_g1 == self.lambda_d == 1
            and self.target_density_enabled
            and not self.source_density_enabled
            and val_each is None
            and not any((self.lambda_g2, self.lambda_r, self.lambda_l1, self.lambda_l2,
                         self.lambda_neighborhood_g1, self.lambda_ct_islands,
                         self.lambda_getis_ord, self.lambda_geary, self.lambda_moran))
        )
        if not supported:
            return super().train(num_epochs, learning_rate, print_each, val_each)
        if self.random_state:
            torch.manual_seed(seed=self.random_state)
        optimizer = torch.optim.Adam([self.M], lr=learning_rate)
        if print_each:
            logging.info("Printing scores every %d epochs.", print_each)

        total_history, cosine_history, kl_history = [], [], []
        for t in range(num_epochs):
            probabilities = F.softmax(self.M, dim=1)
            predicted = torch.matmul(probabilities.t(), self.S_train)
            cosine = self.lambda_g1 * F.cosine_similarity(predicted, self.G_train, dim=0).mean()
            density_log = torch.log(probabilities.sum(dim=0) / self.M.shape[0])
            kl = self.lambda_d * self._density_criterion(density_log, self.d)
            loss = -cosine + kl

            total_history.append(loss.detach())
            cosine_history.append(cosine.detach())
            kl_history.append(kl.detach())
            if print_each and t % print_each == 0:
                print(f"Gene-voxel score: {cosine.item():.3f}, Cell densities reg: {kl.item():.3f}")
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()

        with torch.no_grad():
            output = F.softmax(self.M, dim=1).cpu().numpy()
            # Match upstream's torch float32 0/0 diagnostic payload and dtypes.
            zero = self.M.new_zeros(())
            unused = (zero / 0.0).tolist()
            history = {
                "total_loss": torch.stack(total_history).cpu().numpy(),
                "main_loss": torch.stack(cosine_history).tolist(),
                "vg_reg": [unused] * num_epochs,
                "kl_reg": torch.stack(kl_history).tolist(),
                "entropy_reg": [unused] * num_epochs,
                "val_total_loss": [],
                "val_gene_sim": [],
                "val_sp_sparsity_weighted_sim": [],
                "val_entropy": [],
            }
        return output, history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("original", "optimized"))
    parser.add_argument("section")
    parser.add_argument("output", type=Path)
    parser.add_argument("--epochs", type=int, default=1000)
    parser.add_argument("--attempt", type=int, default=1)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    for name in ("reference", "inputs"):
        link = output / name
        if not link.exists():
            link.symlink_to(SOURCE / name, target_is_directory=True)
    (output / "sections").mkdir(exist_ok=True)
    if args.mode == "optimized":
        mapping_optimizer.Mapper = OptimizedMapper
    run_section.ROOT = output
    sys.argv = [sys.argv[0], args.section, "--epochs", str(args.epochs),
                "--attempt", str(args.attempt)]
    run_section.main()


if __name__ == "__main__":
    main()
