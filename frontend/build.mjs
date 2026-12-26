import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, readdir, rename, rm, writeFile } from "node:fs/promises";
import { basename, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const frontend = fileURLToPath(new URL(".", import.meta.url));
const config = JSON.parse(await readFile(join(frontend, "tsconfig.json"), "utf8"));
const destination = new URL("../custom_components/ha_network_center/frontend/ha_network_center.js", import.meta.url);
const staging = await mkdtemp(join(frontend, ".build-"));

try {
  execFileSync(process.execPath, [
    join(frontend, "node_modules/typescript/bin/tsc"), "-p", "tsconfig.json", "--outDir", staging,
  ], { cwd: frontend, stdio: "inherit" });

  // These are global scripts. The configured order loads catalogs before their consumers.
  // English is the fallback and stays in the bundle; each other language is delivered as
  // its own script beside it, which the bundle loads when a reader first needs it.
  const languages = new Map();
  const scripts = [];
  for (const source of config.files) {
    const emitted = relative(config.compilerOptions.rootDir, source).replace(/\.ts$/, ".js");
    // One strict-mode directive covers the entire assembled script.
    const script = (await readFile(join(staging, emitted), "utf8")).replace(/^"use strict";\r?\n/, "");
    const language = /^messages-([a-z]{2}(?:-[A-Z]{2})?)\.js$/.exec(basename(emitted))?.[1];
    if (language && language !== "en") languages.set(language, script);
    // The minifier leaves the text of a style sheet as it is written: its comments and its
    // indentation stay in the sources too.
    else if (emitted.endsWith("-styles.js")) scripts.push(script.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\n\s+/g, "\n"));
    else scripts.push(script);
  }
  // Standalone Lovelace cards do not load the integration's native options form.
  const translations = new URL("../custom_components/ha_network_center/translations/", import.meta.url);
  const catalogs = {};
  for (const file of (await readdir(translations)).filter(name => name.endsWith(".json")).sort()) {
    const {options, selector} = JSON.parse(await readFile(new URL(file, translations), "utf8"));
    // The equipment form is in sections; the merge preview names its fields from all of them.
    const node = Object.assign({}, ...Object.values(options.step.node.sections).map(section => section.data));
    catalogs[file.slice(0, -5)] = {node, rule: options.step.edit_alert_rule.data,
      values: selector.node.options};
  }
  scripts.unshift("const mergeFormCatalogs = " + JSON.stringify({en: catalogs.en}) + ";");
  const bundle = join(staging, "bundle.js");
  // The sources keep their comments; the delivered script is minified, which removes about
  // a third of its weight. The release package adds a compressed copy (see build_package.py).
  const { transform } = await import("esbuild");
  const { code } = await transform('"use strict";\n' + scripts.join(""), {
    minify: true, target: "es2022", legalComments: "none", charset: "utf8",
  });
  await writeFile(bundle, code);
  await rename(bundle, destination);
  // A language script registers its messages and the names of the native form in that language.
  const delivered = new Set(["en"]);
  for (const [language, script] of languages) {
    const name = /const (topologyMessages[A-Z][A-Za-z]+) =/.exec(script)?.[1];
    if (!name || !catalogs[language]) throw new Error("No catalog to deliver for " + language);
    const { code: catalog } = await transform(
      '"use strict";\nhaNetworkCenterCatalog(' + JSON.stringify(language) + ", (() => {" + script + "\nreturn " + name + ";})(), "
        + JSON.stringify(catalogs[language]) + ");",
      { minify: true, target: "es2022", legalComments: "none", charset: "utf8" });
    const staged = join(staging, "catalog-" + language + ".js");
    await writeFile(staged, catalog);
    await rename(staged, new URL("catalog-" + language + ".js", destination));
    delivered.add(language);
  }
  // Every language of the native translations has its script: the bundle names them all.
  const missing = Object.keys(catalogs).filter(language => !delivered.has(language));
  if (missing.length) throw new Error("Languages without a frontend catalog: " + missing.join(", "));
} finally {
  await rm(staging, { recursive: true, force: true });
}

// The quality charts and the part of Apache ECharts they use form a separate module,
// loaded by the panel only when its Quality tab opens. It is type-checked, then bundled
// with the licence notices of the libraries it contains.
execFileSync(process.execPath, [join(frontend, "node_modules/typescript/bin/tsc"), "-p", "charts/tsconfig.json"],
  { cwd: frontend, stdio: "inherit" });
const notice = async (path) => (await readFile(join(frontend, "node_modules", path), "utf8")).trim().replaceAll("*/", "* /");
const versions = async (name) => JSON.parse(await readFile(join(frontend, "node_modules", name, "package.json"), "utf8")).version;
const banner = [
  "/*! Network Center quality charts. Bundles:",
  ` * Apache ECharts ${await versions("echarts")} (Apache License 2.0, https://www.apache.org/licenses/LICENSE-2.0)`,
  ...(await notice("echarts/NOTICE")).split("\n").map(line => " * " + line),
  ` * ZRender ${await versions("zrender")} (BSD 3-Clause License)`,
  ...(await notice("zrender/LICENSE")).split("\n").map(line => " * " + line),
  ` * tslib ${await versions("tslib")} (0BSD)`,
  " */",
].join("\n");
const { build } = await import("esbuild");
await build({
  entryPoints: [join(frontend, "charts/quality-charts.ts")],
  outfile: fileURLToPath(new URL("../custom_components/ha_network_center/frontend/quality-charts.js", import.meta.url)),
  bundle: true, format: "esm", target: "es2022", minify: true, legalComments: "none",
  banner: { js: banner }, logLevel: "warning",
});
