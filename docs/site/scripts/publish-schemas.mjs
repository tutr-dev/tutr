// Copy the schemas Tutr ships into the built site at the path their `$id`
// names, so each `https://tutr.dev/schemas/...` identifier has a file to serve.
// The package's copies are the only source; the site never keeps its own.
import { copyFileSync, mkdirSync, readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const source = fileURLToPath(new URL('../../../src/tutr/resources/tutr/schemas/', import.meta.url));
const output = fileURLToPath(new URL('../dist/', import.meta.url));
const prefix = 'https://tutr.dev/';
const failures = [];
const published = [];

for (const name of readdirSync(source).filter((file) => file.endsWith('.schema.json')).sort()) {
  const id = JSON.parse(readFileSync(join(source, name), 'utf8')).$id;
  if (typeof id !== 'string' || !id.startsWith(`${prefix}schemas/`) || !id.endsWith(`/${name}`)) {
    failures.push(`${name}: $id ${JSON.stringify(id)} must be ${prefix}schemas/<area>/<version>/${name}`);
    continue;
  }
  const target = join(output, id.slice(prefix.length));
  mkdirSync(dirname(target), { recursive: true });
  copyFileSync(join(source, name), target);
  published.push(id.slice(prefix.length - 1));
}

if (failures.length) {
  console.error(failures.join('\n'));
  process.exitCode = 1;
} else {
  console.log(`Published ${published.length} schemas: ${published.join(', ')}`);
}
