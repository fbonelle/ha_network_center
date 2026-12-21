// The frontend is built from global scripts joined in the order tsconfig.json lists them
// (see build.mjs). A function declaration is hoisted over the whole bundle, but a class or a
// `const` exists only from its line on: a statement that runs while the bundle loads (a
// prototype assignment, an element registration, a class that extends another) must find
// every class and constant it names declared earlier in that order. This test reads the
// sources as the build joins them and names the first statement that would run too early.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const frontend = new URL("../", import.meta.url);
const files = JSON.parse(readFileSync(new URL("tsconfig.json", frontend), "utf8")).files;

/** The classes and top-level constants of the bundle, each with the place it is declared at. */
function declarations() {
  const found = new Map();
  files.forEach((file, order) => {
    readFileSync(new URL(file, frontend), "utf8").split("\n").forEach((line, index) => {
      const match = /^(?:abstract\s+)?class\s+([A-Za-z_$][\w$]*)|^(?:const|let)\s+([A-Za-z_$][\w$]*)\s*[:=]/.exec(line);
      const name = match?.[1] ?? match?.[2];
      if (name && !found.has(name)) found.set(name, {file, order, line: index + 1});
    });
  });
  return found;
}

/** The statements that run while the bundle loads: those at the top level that declare nothing. */
function loadTimeStatements(text) {
  const statements = [];
  text.split("\n").forEach((line, index) => {
    const extended = /^(?:abstract\s+)?class\s+[\w$]+(?:<[^>]*>)?\s+extends\s+([A-Za-z_$][\w$]*)/.exec(line);
    if (extended) statements.push({line: index + 1, names: [extended[1]]});
    else if (/^(?:[A-Za-z_$][\w$]*\s*(?:\.|\()|if\s*\()/.test(line)) {
      statements.push({line: index + 1, names: [...line.replace(/"[^"]*"|'[^']*'/g, "").matchAll(/[A-Za-z_$][\w$]*/g)].map(match => match[0])});
    }
  });
  return statements;
}

test("every statement that runs while the bundle loads finds the classes and constants it names", () => {
  const declared = declarations();
  let checked = 0;
  files.forEach((file, order) => {
    for (const statement of loadTimeStatements(readFileSync(new URL(file, frontend), "utf8"))) {
      for (const name of statement.names) {
        const place = declared.get(name);
        if (!place) continue;
        checked++;
        const before = place.order < order || (place.order === order && place.line < statement.line);
        assert.ok(before, `${file}:${statement.line} names ${name}, declared later in ${place.file}:${place.line}`);
      }
    }
  });
  assert.ok(checked > 100, "the load-time statements were read: " + checked);
});

test("each source is listed once in the build", () => {
  assert.equal(new Set(files).size, files.length);
});
