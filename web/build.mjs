import { build } from 'esbuild';
import { copyFile, mkdir, readFile, writeFile } from 'node:fs/promises';
import { execFileSync } from 'node:child_process';
import { dirname, resolve, join } from 'node:path';
import { fileURLToPath } from 'node:url';

process.chdir(dirname(fileURLToPath(import.meta.url)));
const out = resolve('../lecture_asides/web_assets');
await mkdir(out, { recursive: true });
const result = await build({
  entryPoints: ['src/main.jsx'], bundle: true, format: 'iife', outfile: join(out, 'workspace.js'),
  target: ['safari16.4'], minify: true, jsx: 'automatic', metafile: true, legalComments: 'none',
  define: { 'process.env.NODE_ENV': '"production"' },
});
execFileSync('./node_modules/.bin/tailwindcss', ['-i', 'src/styles.css', '-o', join(out, 'workspace.css'), '--minify'], { stdio: 'inherit' });
await copyFile('index.html', join(out, 'index.html'));
const dependencies = new Set();
for (const file of Object.keys(result.metafile.inputs)) {
  const match = file.match(/node_modules\/(?:.*\/node_modules\/)?((?:@[^/]+\/)?[^/]+)/);
  if (match) dependencies.add(match[1]);
}
for (const [font, weights] of [['dm-sans', [400, 600]], ['spectral', [400, 600]]]) {
  dependencies.add('@fontsource/' + font);
  for (const weight of weights) {
    const file = font + '-latin-' + weight + '-normal.woff2';
    await copyFile('node_modules/@fontsource/' + font + '/files/' + file, join(out, file));
  }
}
dependencies.add('tailwindcss');
const notices = [];
for (const name of [...dependencies].sort()) {
  let license;
  for (const filename of ['LICENSE', 'LICENSE.txt', 'LICENSE.md', 'LICENSE-MIT', 'OFL.txt']) {
    try { license = await readFile('node_modules/' + name + '/' + filename, 'utf8'); break; }
    catch (error) { if (error.code !== 'ENOENT') throw error; }
  }
  if (!license) throw Error('Missing bundled license for ' + name);
  notices.push(name + '\n\n' + license.trim());
}
await writeFile(join(out, 'THIRD-PARTY.txt'), notices.join('\n\n----\n\n') + '\n');
