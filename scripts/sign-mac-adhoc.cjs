const { execFileSync } = require("node:child_process");
const { join } = require("node:path");

// Keep the repackaged Electron bundle runnable on Apple Silicon without
// claiming a Developer ID signature. Used only when identity discovery is off.
module.exports = ({ appOutDir, packager }) => {
  const app = join(appOutDir, packager.appInfo.productFilename + ".app");
  execFileSync("codesign", ["--force", "--deep", "--sign", "-", "--timestamp=none", app], { stdio: "inherit" });
  execFileSync("codesign", ["--verify", "--deep", "--strict", app], { stdio: "inherit" });
};
