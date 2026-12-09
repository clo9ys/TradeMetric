import { readdirSync } from 'node:fs';
import { spawnSync } from 'node:child_process';

const files = readdirSync('tests').filter(name => name.endsWith('.test.mjs')).map(name => `tests/${name}`);
// Each file starts Vite/esbuild; run sequentially to limit peak memory use.
const result = spawnSync(process.execPath, ['--test', '--test-concurrency=1', ...files], { stdio: 'inherit' });
if (result.error) console.error('Не удалось запустить тесты:', result.error.message);
process.exit(result.status ?? 1);
