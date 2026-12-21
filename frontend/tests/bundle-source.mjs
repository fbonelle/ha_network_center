// The frontend as the unit tests evaluate it: the bundle, then every language script the
// panel would load on demand, so that each language reads as it does once loaded.
import { readdirSync, readFileSync } from "node:fs";

const frontend = new URL("../../custom_components/ha_network_center/frontend/", import.meta.url);
/** The bundle alone: English, and the loader of the other languages. */
export const bundleAlone = readFileSync(new URL("ha_network_center.js", frontend), "utf8");
/** The language scripts delivered beside the bundle, by language. */
export const catalogs = Object.fromEntries(readdirSync(frontend).filter(name => /^catalog-[a-z]{2}\.js$/.test(name)).sort()
  .map(name => [name.slice(8, 10), readFileSync(new URL(name, frontend), "utf8")]));
export const bundle = [bundleAlone, ...Object.values(catalogs)].join("\n");
