import { cpSync, mkdirSync, rmSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = dirname(dirname(fileURLToPath(import.meta.url)));
const vendor = join(root, 'static', 'vendor');

rmSync(vendor, { recursive: true, force: true });
mkdirSync(join(vendor, 'bootstrap'), { recursive: true });
mkdirSync(join(vendor, 'bootstrap-icons', 'fonts'), { recursive: true });

cpSync(join(root, 'node_modules', 'bootstrap', 'dist', 'css', 'bootstrap.min.css'),
  join(vendor, 'bootstrap', 'bootstrap.min.css'));
cpSync(join(root, 'node_modules', 'bootstrap', 'dist', 'js', 'bootstrap.bundle.min.js'),
  join(vendor, 'bootstrap', 'bootstrap.bundle.min.js'));
cpSync(join(root, 'node_modules', 'bootstrap-icons', 'font', 'bootstrap-icons.min.css'),
  join(vendor, 'bootstrap-icons', 'bootstrap-icons.min.css'));
cpSync(join(root, 'node_modules', 'bootstrap-icons', 'font', 'fonts'),
  join(vendor, 'bootstrap-icons', 'fonts'), { recursive: true });

console.log('Synced Bootstrap assets to static/vendor');
