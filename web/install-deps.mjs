// Install the frontend packages OUTSIDE OneDrive, then link them in.  Run from web/:
//
//     node install-deps.mjs
//
// WHY: OneDrive locks and syncs files while npm writes them (tens of thousands of files), and npm
// deletes a node_modules that is a link. So npm runs in C:\Users\<you>\.dalalbot\web-deps (a copy
// of package.json + package-lock.json), and web\node_modules is a junction to its node_modules.
// `npm run dev` / `npm test` only READ node_modules, so they work through the junction.
//
// It uses npm 11 through npx (your global npm is not changed): the npm 10 that comes with Node 22
// crashes ("reading 'edgesOut'") on vitest 5's optional peer packages.
//
// To add a package: put it in package.json (exact version), then run this script again.
// Don't run `npm install` inside web\ itself: npm would delete the junction.

import { execSync } from "node:child_process";
import { copyFileSync, existsSync, lstatSync, mkdirSync, rmSync, symlinkSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const NPM = "npx -y npm@11.21.2";
const here = import.meta.dirname;
const deps = join(homedir(), ".dalalbot", "web-deps");
mkdirSync(deps, { recursive: true });

for (const file of ["package.json", "package-lock.json"]) {
  if (existsSync(join(here, file))) copyFileSync(join(here, file), join(deps, file));
}
console.log(`Installing packages in ${deps} ...`);
execSync(`${NPM} install --no-fund`, { cwd: deps, stdio: "inherit" });
copyFileSync(join(deps, "package-lock.json"), join(here, "package-lock.json")); // keep the lock file with the code

const link = join(here, "node_modules");
if (existsSync(link) && !lstatSync(link).isSymbolicLink()) {
  console.log("Replacing a real web\\node_modules folder with the junction ...");
  rmSync(link, { recursive: true, force: true });
}
if (!existsSync(link)) symlinkSync(join(deps, "node_modules"), link, "junction");
console.log(`Done: web\\node_modules -> ${join(deps, "node_modules")}`);
