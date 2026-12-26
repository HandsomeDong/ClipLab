#!/usr/bin/env node

import { existsSync, mkdirSync, readdirSync, readFileSync, rmSync } from "node:fs";
import path from "node:path";
import process from "node:process";
import { spawnSync } from "node:child_process";

const projectRoot = process.cwd();
const backendRoot = path.join(projectRoot, "backend");
const entryFile = path.join(backendRoot, "cliplab_backend", "__main__.py");
const isWindows = process.platform === "win32";
const distDir = path.join(backendRoot, "dist", isWindows ? "win" : "");
const buildRoot = path.join(backendRoot, "build", "pyinstaller");
const binaryName = "cliplab-backend";
const binaryPath = isWindows
  ? path.join(distDir, binaryName, binaryName + ".exe")
  : path.join(distDir, binaryName);
const args = process.argv.slice(2);
const dryRun = args.includes("--dry-run");
const help = args.includes("--help") || args.includes("-h");

function printUsage() {
  console.log(`Usage: node scripts/build-backend-binary.mjs [--dry-run]

Build the packaged Python backend binary for the current host platform and architecture.

Options:
  --dry-run   Print the PyInstaller command without running it
  --help      Show this help message`);
}

function run(command, commandArgs) {
  console.log(`> ${command} ${commandArgs.join(" ")}`);
  if (dryRun) {
    return;
  }

  const result = spawnSync(command, commandArgs, {
    cwd: projectRoot,
    stdio: "inherit"
  });

  if (result.error) console.error(result.error);
  if (result.status !== 0) {
    process.exit(result.status ?? 1);
  }
}

if (help) {
  printUsage();
  process.exit(0);
}

if (!existsSync(entryFile)) {
  console.error(`Backend entry file not found: ${entryFile}`);
  process.exit(1);
}

mkdirSync(distDir, { recursive: true });
mkdirSync(buildRoot, { recursive: true });

if (existsSync(binaryPath) && !dryRun) {
  rmSync(binaryPath, { force: true });
}

const sttnOptions = [];
if (isWindows) {
  // Keep the converter out of the installed application. It verifies both
  // the upstream checkpoint and the generated DirectML graph.
  run("uv", [
    "run", "--no-project", "--python", "3.12", "--with", "onnx==1.24.0",
    "--with", "numpy==2.3.5", "scripts/prepare-sttn.py"
  ]);
  sttnOptions.push(
    "--add-data", path.join(backendRoot, "build", "sttn", "sttn.onnx") + ":models",
    "--add-data", path.join(projectRoot, "scripts", "licenses") + ":licenses",
    "--collect-data", "onnxruntime", "--collect-binaries", "onnxruntime"
  );
}

const pyInstallerArgs = [
  "run",
  "--project",
  "backend",
  "--locked",
  "--with",
  "pyinstaller==6.22.3",
  "pyinstaller",
  "--noconfirm",
  "--clean",
  // A Windows onefile bootloader spawns a second process which survives
  // Electron's shutdown. With onedir the spawned executable is the server.
  isWindows ? "--onedir" : "--onefile",
  "--name",
  binaryName,
  "--distpath",
  distDir,
  "--workpath",
  path.join(buildRoot, "work"),
  "--specpath",
  path.join(buildRoot, "spec"),
  "--paths",
  backendRoot,
  "--hidden-import",
  "h11",
  "--hidden-import",
  "uvicorn.loops.asyncio",
  "--hidden-import",
  "uvicorn.protocols.http.h11_impl",
  "--hidden-import",
  "uvicorn.lifespan.on",
  "--collect-all",
  "imageio_ffmpeg",
  ...sttnOptions,
  entryFile
];

run("uv", pyInstallerArgs);

if (!dryRun && !existsSync(binaryPath)) {
  console.error(`Expected backend binary was not generated: ${binaryPath}`);
  process.exit(1);
}

if (isWindows && !dryRun) {
  // PyInstaller can collect OpenBLAS twice. Keep the top-level DLL which
  // the Windows loader can find, only if both files are byte-for-byte equal.
  const root = path.join(distDir, binaryName, "_internal");
  const libs = path.join(root, "numpy.libs");
  if (existsSync(libs)) {
    for (const name of readdirSync(libs)) {
      if (!/^libscipy_openblas64_[\w-]+\.dll$/i.test(name)) continue;
      const duplicate = path.join(libs, name);
      const primary = path.join(root, name);
      if (existsSync(primary) && readFileSync(primary).equals(readFileSync(duplicate))) {
        rmSync(duplicate);
      }
    }
  }
}

if (!dryRun) {
  console.log(`Backend binary ready: ${binaryPath}`);
}
