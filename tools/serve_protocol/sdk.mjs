// Resolve only the explicitly installed, pinned SDK; no global fallback.
import { createRequire } from 'node:module';
import { existsSync, readFileSync, realpathSync } from 'node:fs';
import { resolve, sep } from 'node:path';

export function loadSdk(directory, expectedVersion = '7.47.0') {
  if (!directory) throw new Error('explicit SDK directory is required');
  const requested = realpathSync(directory);
  const manifest = resolve(requested, 'package.json');
  const direct = existsSync(manifest) && JSON.parse(readFileSync(manifest, 'utf8')).name === 'openai';
  const root = direct ? requested : realpathSync(resolve(requested, 'node_modules/openai'));
  const metadata = JSON.parse(readFileSync(resolve(root, 'package.json'), 'utf8'));
  if (metadata.name !== 'openai' || !['6.34.0', '7.47.0'].includes(expectedVersion) ||
      metadata.version !== expectedVersion)
    throw new Error('SDK version drift');
  const require = createRequire(resolve(root, 'package.json'));
  const entry = realpathSync(require.resolve(root));
  if (!entry.startsWith(root + sep)) throw new Error('SDK resolved outside pinned package');
  return { OpenAI: require(entry).OpenAI, version: metadata.version };
}
