# Rust lint policy

Vendor the shared [Cargo lints](policy/lints.toml) and
[Clippy settings](policy/clippy.toml) into each consumer. Cargo inherits lints
within a workspace, not across repositories. The snapshots keep normal Cargo
and Clippy commands working without fetching the policy.

## Adopt or update the policy

1. Pin line endings in the consumer's `.gitattributes` so Git checkouts
   preserve the bytes covered by the digest:

   ```gitattributes
   /Cargo.toml text eol=lf
   /clippy.toml text eol=lf
   ```

2. Check out a reviewed full commit of this repository. Use Git and Python
   3.11 or newer. Run the exporter from that checkout:

   ```sh
   python3 /path/to/rust-lint-policy/scripts/vendor.py /path/to/consumer
   ```

   For a workspace root, add `--workspace`. Keep `[lints]` with
   `workspace = true` in each package manifest that should inherit the settings.

3. Inspect the diff. The exporter wraps an exact, unmarked copy or adds a new
   region. If it reports an overlap on first adoption, compare the old settings
   with the policy, remove the shared entries yourself, and rerun. Keep local
   additions outside the markers. To add a lint to a shared tool table, use a
   separate table for the lint, for example:

   ```toml
   [lints.rust.missing_docs]
   level = "warn"
   ```

   In a workspace, prefix that table with `workspace.`. Use source-level
   expectations for narrow exceptions to shared lints.

4. Run the consumer's gates and commit both generated regions. Each header
   records the policy commit and SHA-256 of the exact generated TOML body.

## Check for drift in CI

Check out the same full policy commit alongside the consumer. Run the same
export command with `--check`, and keep the consumer's usual Cargo and Clippy
gates. Update the CI checkout pin when you update the snapshots.

The exporter refuses edited regions, overlapping settings, symlinked targets,
and a competing `.clippy.toml`. Resolve conflicts before retrying; do not
recompute a digest to approve an edit. Run against a consumer with no other
writers: the files are replaced individually, not as a transaction. If an
interruption leaves different commits in the headers, rerun the export.

## Change the shared policy

Edit the files in [policy](policy/), run
`python3 -m unittest discover -s tests`, then review and commit before exporting.
Keep consumer-specific settings outside the producer policy.
