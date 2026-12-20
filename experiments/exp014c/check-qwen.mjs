// Offline, targeted verification of the diagnostic expression in Qwen Code.
// No checkout edits, network requests or execution of the upstream application.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { runInNewContext } from 'node:vm';
import { fileURLToPath } from 'node:url';
import { stripTypeScriptTypes } from 'node:module';

const patch = fileURLToPath(new URL('./qwen-cache-log.patch', import.meta.url));
const root = process.argv[2];
assert.ok(root, 'Expected the path to the pinned Qwen Code checkout');
const dir = 'packages/core/src/services';
const src = 'chatCompressionService.ts';
const specs = 'chatCompressionService.test.ts';
const files = new Map([
  [src, '0e31cbc37e8be89771781f5721182bce00b1fc86'],
  [specs, 'f3bba58aa7e6fe6015de760f6e0e3380c597d912'],
]);

function verifyExpression(source, fallback) {
  const prefix = 'sharedResult.usage?.cachedContentTokenCount ?? ';
  const lines = source.split('\n').filter(line => line.includes(prefix));
  assert.equal(lines.length, 1);
  assert.equal(lines[0].trim(), '`${' + prefix + fallback + '}`,');
  // Execute only the exact template literal checked above, without its comma.
  const expression = lines[0].trim().slice(0, -1);
  return [undefined, {}, {cachedContentTokenCount: 0}, {cachedContentTokenCount: 18944}]
    .map(usage => runInNewContext(expression, {sharedResult: {usage}}, {timeout: 1000}));
}

const scratch = mkdtempSync(join(tmpdir(), 'cst-qwen-'));
const git = (...args) => execFileSync('git', args, {cwd: scratch, encoding: 'utf8'}).trim();
const read = name => readFileSync(join(scratch, dir, name), 'utf8');
try {
  mkdirSync(join(scratch, dir), {recursive: true});
  for (const [file, expected] of files) {
    const input = join(root, dir, file);
    const path = join(dir, file);
    writeFileSync(join(scratch, path), readFileSync(input));
    assert.equal(git('hash-object', path), expected, file);
  }
  const before = verifyExpression(read(src), '0');
  git('apply', '--check', patch);
  git('apply', patch);
  for (const name of files.keys()) {
    stripTypeScriptTypes(read(name), {mode: 'transform'});
  }
  const after = verifyExpression(read(src), "'unknown'");
  assert.deepEqual(before, ['0', '0', '0', '18944']);
  assert.deepEqual(after, ['unknown', 'unknown', '0', '18944']);
  git('apply', '--reverse', '--check', patch);
  console.log(JSON.stringify({before, after}));
} finally {
  rmSync(scratch, {recursive: true, force: true});
}
