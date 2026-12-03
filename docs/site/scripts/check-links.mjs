import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../dist/', import.meta.url));
const failures = [];
let count = 0;

function* htmlFiles(directory) {
  for (const entry of readdirSync(directory, { withFileTypes: true })) {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) yield* htmlFiles(path);
    else if (path.endsWith('.html')) yield path;
  }
}

for (const page of htmlFiles(root)) {
  const html = readFileSync(page, 'utf8');
  for (const [, href] of html.matchAll(/\bhref="([^"]+)"/g)) {
    if (/^(?:[a-z][a-z\d+.-]*:|\/\/)/i.test(href)) continue;
    const [pathname, fragment] = href.split('#');
    const path = decodeURIComponent(pathname.split('?')[0]);
    let target = path.startsWith('/') ? join(root, path) : resolve(dirname(page), path);
    if (!path || path.endsWith('/')) target = join(target, path ? 'index.html' : '');
    if (!path) target = page;
    else if (!existsSync(target) && existsSync(join(target, 'index.html'))) target = join(target, 'index.html');
    count++;
    if (!existsSync(target)) {
      failures.push(`${relative(root, page)} → ${href} (missing file)`);
    } else if (fragment && target.endsWith('.html')) {
      const ids = [...readFileSync(target, 'utf8').matchAll(/\bid="([^"]*)"/g)].map((match) => match[1]);
      if (!ids.includes(decodeURIComponent(fragment))) failures.push(`${relative(root, page)} → ${href} (missing anchor)`);
    }
  }
}

if (failures.length) {
  console.error(failures.join('\n'));
  process.exitCode = 1;
} else {
  console.log(`Checked ${count} local links and anchors: no broken links.`);
}
