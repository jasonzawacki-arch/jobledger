// Runs a function from a TypeScript module on JSON input, for tests that compare TS with Python.
// Usage: node tools/ts_eval.mjs src/engine/matcher.ts match < input.json   (input: list of argument lists)
import fs from 'node:fs';
import path from 'node:path';
import { load } from './ts_load.mjs';
const [file, fn] = process.argv.slice(2);
const f = load(path.resolve(file))[fn];
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(input.map((args) => f(...args))));
