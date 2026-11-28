# BioOpt Studio

BioOpt Studio is a local workspace for deploying and optimizing small, documented scientific workloads. It uses BioOpt's paired benchmark for measurement and Codex for repository inspection and candidate implementation. Each quest saves its state to disk so the project can be inspected from another browser session and continued after a restart.

## Start the workspace

Use Linux with Python 3.10 or newer, Git, bubblewrap (`bwrap`), and a signed-in Codex CLI. Some task recipes use `uv` to install a separate Python environment. From a source checkout, run:

```sh
PYTHONPATH=src python3 -m bioopt studio --port 21880 --data-dir runs/studio
```

The installed equivalent is `bioopt studio`. Open `http://127.0.0.1:21880` and enter the token from `runs/studio/access-token`. The server listens on loopback. To use a browser on another machine, forward the port over SSH and open the same URL locally:

```sh
ssh -N -L 21880:127.0.0.1:21880 HOST
```

`--codex` selects a Codex CLI executable. `--model` can override its configured model. Choose an available compute allocation before starting a task. Studio inherits visible devices and available CPU affinity from its host process. Submitting the form records a quest. Choose **Deploy** to prepare the original implementation, then **Start optimization** to authorize the baseline and candidate measurements. One quest action executes at a time in each runtime directory.

## Start from the project's minimum inputs

- Enter a public GitHub repository URL. An optional ref can pin a branch, tag or commit. The deployment records the resolved commit.
- Supply a small dataset you can use. Point to an example inside the repository, supply a supported external source, or let the plan choose the documented repository example when one exists. Supply a specific example path when the repository contains several workloads.
- Make the install instructions, normal entry point, and output definition available in the repository. The optional hint can identify a tutorial or clarify the intended workload. A task lacking a reproducible command or a comparable artifact needs a corrected plan or an explicit preset.

The generic planner uses the repository as documentation for a bounded command manifest. It supports a limited set of automatically executable Python setup commands. Review the deployment's selected input, command, and outputs before starting. Repositories requiring complex installs, special runtimes, or a format-aware scientific verifier can use a site-maintained preset. Presets are code in the repository, and the browser selects one by ID.

Deployment retries reuse the quest's setup cache. Verified Python wheels can also be placed in the quest's `.bioopt-setup-runtime/wheelhouse/` when registry access is unreliable.

The optional SpatialZ preset pins the official SpatialZ revision and its public MERFISH tutorial example. Its task recipe owns the dependency setup, generation parameters, and output comparison. Quest scheduling and the Codex runner use the same interfaces for SpatialZ and custom projects. The preset measures its declared small reconstruction workload and cannot establish full-volume performance by itself.

### Add a preset

Keep algorithm-specific code in `src/bioopt/studio/presets/` and register its descriptor in [`presets/__init__.py`](../src/bioopt/studio/presets/__init__.py). A descriptor contains a stable `id`, a `title`, a `description`, a `repository`, an optional pinned `ref` and default `data`, and a `plan`. The plan describes the interpreter, checkout-relative working directory, setup argument arrays, run arguments, output filenames, timing scope, and equivalence contract. A custom `validate` command belongs to the trusted preset. List recipe and verifier files in `adapter_files` so the deployment captures their exact versions.

During a benchmark, `{source}` resolves to the implementation being measured, `{data}` to the frozen input and `{output}` to that command's writable directory. `{python}` selects the deployed interpreter, and `{adapter}` addresses the copied recipe files. Verifier commands receive `{baseline}` and `{candidate}` as the two result directories. Copy the [SpatialZ descriptor](../src/bioopt/studio/presets/spatialz/__init__.py) structure when an explicit recipe is needed for another algorithm.

## Follow the experiment loop

1. **Deploy.** Resolve and retain the original code, data and run plan. Preserve source identity and input hashes. Deployment never substitutes a candidate for the original.
2. **Qualify the baseline.** Run the original command against itself using the frozen evaluation contract. A repeatability failure blocks optimization until the workload or evaluator is corrected.
3. **Propose.** Ask Codex to implement a bounded change in an isolated source copy. Provide prior decisions and benchmark evidence as context. Save the patch and the proposed hypothesis.
4. **Measure and decide.** Run incumbent and candidate in alternating order under the same task contract. Bubblewrap blocks network access and limits writes to that invocation's output and temporary directories. The evaluator checks the declared output artifacts and the median paired speedup. Only a passing candidate that reaches the configured threshold becomes the next incumbent.
5. **Continue or pause.** The controller keeps an explicit attempt budget and records rejected trials. Closing the web page leaves the job with the server. A requested pause takes effect at a checkpoint. After a process restart, resume explicitly from the last durable state. An incomplete attempt has its own retained evidence.

The generic evaluator uses byte-exact comparisons for declared output files. A task whose scientific outputs are stochastic or use nondeterministic serialization needs a suitable deterministic wrapper or a trusted preset with format-specific checks. The runner evaluates the declared workload and verifier. Study design and downstream scientific validity still require the appropriate domain review. Setup executes approved, bounded package-install commands or trusted preset code. Use repositories and datasets you are authorized to run, and use a compute account or container appropriate for untrusted third-party code.

Each quest workspace contains a deployment record, setup and model logs, candidate patches, phase events, and benchmark receipts. Keep public archives in the [trajectory format](../trajectories/README.md) after review. The optimizer uses the current quest evidence to choose another attempt. Measuring cross-task transfer or recursive improvement requires a separate study.

## Verify the Studio locally

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_studio*.py' -v
```

These acceptance cases use synthetic text and integer workloads. They cover the local HTTP boundary, isolated execution, exact output comparison, deployment from a repository example, independent candidate files, multi-round promotion and rejection, and restart recovery. They can run without contacting the Codex model or running a scientific workload.
