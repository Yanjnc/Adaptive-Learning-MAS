// 前端样式与术语守卫：组件样式只能引用设计令牌，不得写死字面色值；
// 界面文案与注释不得使用 GLOSSARY 的 Avoid 词「卡片」。
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const srcRoot = fileURLToPath(new URL('../src', import.meta.url));
const tokenFile = 'styles.css';
const colorPattern = /#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\(/;
const tokenDefPattern = /^\s*--[\w-]+\s*:/;
const avoidTerms = ['卡片'];
const violations = [];

function walk(dir) {
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full);
    else if (/\.(vue|css|ts)$/.test(name)) check(full);
  }
}

function report(file, line, message) {
  violations.push(`${relative(srcRoot, file)}:${line}: ${message}`);
}

function check(file) {
  const lines = readFileSync(file, 'utf8').split('\n');
  const isCss = file.endsWith('.css');
  const isStyleTokenFile = relative(srcRoot, file) === tokenFile;
  let inStyle = isCss;
  lines.forEach((text, index) => {
    const line = index + 1;
    if (!isCss) {
      if (/<style\b/.test(text)) inStyle = true;
      else if (/<\/style>/.test(text)) {
        inStyle = false;
        return;
      }
    }
    if (inStyle) {
      const isTokenDef = isStyleTokenFile && tokenDefPattern.test(text);
      if (!isTokenDef && colorPattern.test(text)) {
        report(file, line, `样式使用字面色值，请改用 styles.css 中的设计令牌: ${text.trim()}`);
      }
    }
    for (const term of avoidTerms) {
      if (text.includes(term)) {
        report(file, line, `使用了 GLOSSARY 的 Avoid 词「${term}」，请改用「块」: ${text.trim()}`);
      }
    }
  });
}

walk(srcRoot);

if (violations.length > 0) {
  console.error(violations.join('\n'));
  console.error(`\n发现 ${violations.length} 处界面令牌/术语违规。`);
  process.exit(1);
}
console.log('界面令牌与术语检查通过。');
