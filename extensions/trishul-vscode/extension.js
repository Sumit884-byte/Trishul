const vscode = require("vscode");
const { spawn } = require("child_process");

function activate(context) {
  const output = vscode.window.createOutputChannel("Trishul");
  context.subscriptions.push(output);

  const runReview = (args) => {
    const folder = vscode.workspace.workspaceFolders?.[0];
    if (!folder) {
      vscode.window.showErrorMessage("Open a repository folder before running Trishul.");
      return;
    }
    const python = vscode.workspace.getConfiguration("trishul").get("pythonCommand", "python");
    output.clear(); output.show(true);
    output.appendLine(`$ ${python} -m apps.api.trishul.cli review ${args.join(" ")}`);
    const process = spawn(python, ["-m", "apps.api.trishul.cli", "review", ...args], { cwd: folder.uri.fsPath, shell: false });
    process.stdout.on("data", (data) => output.append(data.toString()));
    process.stderr.on("data", (data) => output.append(data.toString()));
    process.on("error", (error) => vscode.window.showErrorMessage(`Trishul could not start: ${error.message}`));
    process.on("close", (code) => {
      if (code === 0) vscode.window.showInformationMessage("Trishul: review ready to merge.");
      else if (code === 1) vscode.window.showWarningMessage("Trishul: review needs attention. See the Trishul output panel.");
      else vscode.window.showErrorMessage("Trishul: review failed. See the Trishul output panel.");
    });
  };

  context.subscriptions.push(
    vscode.commands.registerCommand("trishul.reviewWorkingTree", () => runReview([])),
    vscode.commands.registerCommand("trishul.reviewStaged", () => runReview(["--diff", "staged"])),
    vscode.commands.registerCommand("trishul.reviewBranch", async () => {
      const range = await vscode.window.showInputBox({ prompt: "Commit range", value: "main...HEAD", placeHolder: "main...HEAD" });
      if (range) runReview(["--range", range]);
    })
  );
}

function deactivate() {}

module.exports = { activate, deactivate };
