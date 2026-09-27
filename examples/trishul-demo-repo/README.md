# Trishul Demo Repository

This is a small realistic order-service fixture for demonstrating Trishul.
The repository starts from a safe baseline. Apply changes/buggy-feature.patch
to create a staged feature change containing an authorization flaw, missing
input validation, and an inefficient lookup.

## Demo commands

cd examples/trishul-demo-repo
git init
git add .
git commit -m "safe baseline"
git apply changes/buggy-feature.patch
git add .

Review the staged diff from the Trishul UI using this repository path and the
Staged diff option. The existing tests cover the happy path; the changed
source files intentionally lack regression coverage.
