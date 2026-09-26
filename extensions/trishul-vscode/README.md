# Trishul Review for VS Code

This development extension runs the Trishul CLI from the currently open repository.

## Run locally

1. Open the Trishul repository in VS Code.
2. Open `extensions/trishul-vscode` as the extension development folder, or use a multi-root workspace containing the repository.
3. Press `F5` to launch an Extension Development Host.
4. Open a repository in the new window.
5. Open the Command Palette and choose one of:
   - `Trishul: Review Working Tree`
   - `Trishul: Review Staged Changes`
   - `Trishul: Review Branch Range`

The output appears in the `Trishul` output channel. Configure `trishul.pythonCommand` if the `python` command is not your project virtual-environment interpreter.
