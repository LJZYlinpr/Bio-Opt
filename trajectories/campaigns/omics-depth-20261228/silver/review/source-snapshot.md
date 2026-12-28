# Frozen reviewer source snapshots

The five copied `review/source/` trees are stored byte-for-byte in [`source-snapshots.zip`](source-snapshots.zip), preserving their original relative paths. Their original `SHA256SUMS` file is unchanged. The candidate source snapshots are archived as review evidence; their embedded README links are not rebased and are not standalone case pages. Use the public Silver case READMEs linked from the [campaign index](../README.md) for navigable reports.

To restore the original layout and verify the preserved manifest, run these commands from the campaign's `silver/` directory:

```sh
unzip -q review/source-snapshots.zip -d .
(cd review && sha256sum -c SHA256SUMS)
sha256sum -c review/source-snapshots.sha256
```

The ZIP checksum is recorded separately in [`source-snapshots.sha256`](source-snapshots.sha256).