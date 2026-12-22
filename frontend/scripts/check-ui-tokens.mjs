// 前端样式与术语守卫：组件样式只能引用设计令牌，不得写死字面色值；
// 界面文案与注释不得使用 GLOSSARY 的 Avoid 词「卡片」。
// 用法：node scripts/check-ui-tokens.mjs [目标目录]（默认检查 ../src）。
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const defaultRoot = fileURLToPath(new URL('../src', import.meta.url));
const root = process.argv[2] ? resolve(process.argv[2]) : defaultRoot;
const tokenFile = 'styles.css';
const colorPattern = /#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?)\(/;
const tokenDefPattern = /^\s*--[\w-]+\s*:/;
const inlineStylePattern = /(?:^|[\s"'])style\s*=\s*(?:"([^"]*)"|'([^']*)')/g;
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
  violations.push(`${relative(root, file)}:${line}: ${message}`);
}

function checkTerms(file, line, text) {
  for (const term of avoidTerms) {
    if (text.includes(term)) {
      report(file, line, `使用了 GLOSSARY 的 Avoid 词「${term}」，请改用「块」: ${text.trim()}`);
    }
  }
}

function checkStyleSegment(file, line, text, isStyleTokenFile) {
  const isTokenDef = isStyleTokenFile && tokenDefPattern.test(text);
  if (!isTokenDef && colorPattern.test(text)) {
    report(file, line, `样式使用字面色值，请改用 styles.css 中的设计令牌: ${text.trim()}`);
  }
}

function checkInlineStyles(file, line, templateText) {
  for (const match of templateText.matchAll(inlineStylePattern)) {
    const value = match[1] ?? match[2] ?? '';
    if (colorPattern.test(value)) {
      report(file, line, `样式使用字面色值，请改用 styles.css 中的设计令牌: ${value.trim()}`);
    }
  }
}

// 逐行切分 Vue 行内的 <style>、<script> 与模板片段；state 跨行保持。
function scanVueLine(text, state, onStyle, onTemplate, onScript) {
  let pos = 0;
  while (pos < text.length) {
    if (state.inStyle) {
      const closeIdx = text.indexOf('</style>', pos);
      if (closeIdx === -1) {
        onStyle(text.slice(pos));
        return;
      }
      onStyle(text.slice(pos, closeIdx));
      state.inStyle = false;
      pos = closeIdx + '</style>'.length;
    } else if (state.inScript) {
      const closeIdx = text.indexOf('</script>', pos);
      if (closeIdx === -1) {
        onScript(text.slice(pos));
        return;
      }
      onScript(text.slice(pos, closeIdx));
      state.inScript = false;
      pos = closeIdx + '</script>'.length;
    } else {
      const rest = text.slice(pos);
      const styleMatch = /<style\b[^>]*>/.exec(rest);
      const scriptMatch = /<script\b[^>]*>/.exec(rest);
      let match = null;
      let kind = null;
      if (styleMatch && (!scriptMatch || styleMatch.index < scriptMatch.index)) {
        match = styleMatch;
        kind = 'style';
      } else if (scriptMatch) {
        match = scriptMatch;
        kind = 'script';
      }
      if (!match) {
        onTemplate(rest);
        return;
      }
      const start = pos + match.index;
      if (start > pos) onTemplate(text.slice(pos, start));
      if (kind === 'style') state.inStyle = true;
      else state.inScript = true;
      pos = start + match[0].length;
    }
  }
}

// 提取一行 TypeScript 代码中的注释文本，跳过字符串与模板字符串内容。
function extractTsComment(line, state) {
  let comment = '';
  let i = 0;
  while (i < line.length) {
    if (state.inBlock) {
      const end = line.indexOf('*/', i);
      if (end === -1) {
        comment += line.slice(i);
        i = line.length;
      } else {
        comment += line.slice(i, end);
        state.inBlock = false;
        i = end + 2;
      }
      continue;
    }
    if (state.quote) {
      if (line[i] === '\\') {
        i += 2;
        continue;
      }
      if (line[i] === state.quote) state.quote = null;
      i += 1;
      continue;
    }
    const ch = line[i];
    const next = line[i + 1];
    if (ch === '/' && next === '/') {
      comment += line.slice(i + 2);
      i = line.length;
    } else if (ch === '/' && next === '*') {
      state.inBlock = true;
      i += 2;
    } else if (ch === "'" || ch === '"' || ch === '`') {
      state.quote = ch;
      i += 1;
    } else {
      i += 1;
    }
  }
  return comment;
}

// 提取 TypeScript 注释文本（按行）。
function extractTsCommentLines(lines) {
  const state = { inBlock: false, quote: null };
  const result = [];
  lines.forEach((line, index) => {
    const comment = extractTsComment(line, state);
    if (comment) result.push([index + 1, comment]);
  });
  return result;
}

function check(file) {
  const content = readFileSync(file, 'utf8');
  const lines = content.split('\n');
  const rel = relative(root, file);
  const isCss = file.endsWith('.css');
  const isTs = file.endsWith('.ts');
  const isStyleTokenFile = rel === tokenFile;

  if (isTs) {
    for (const [line, text] of extractTsCommentLines(lines)) {
      checkTerms(file, line, text);
    }
    return;
  }

  const state = { inStyle: isCss, inScript: false };
  const scriptCommentState = { inBlock: false, quote: null };
  lines.forEach((text, index) => {
    const line = index + 1;
    if (isCss) {
      checkStyleSegment(file, line, text, isStyleTokenFile);
      checkTerms(file, line, text);
      return;
    }
    let styleText = '';
    let templateText = '';
    let scriptText = '';
    scanVueLine(
      text,
      state,
      (segment) => {
        styleText += segment;
      },
      (segment) => {
        templateText += segment;
      },
      (segment) => {
        scriptText += segment;
      },
    );
    if (styleText) {
      checkStyleSegment(file, line, styleText, isStyleTokenFile);
      checkTerms(file, line, styleText);
    }
    if (templateText) {
      checkInlineStyles(file, line, templateText);
      checkTerms(file, line, templateText);
    }
    if (scriptText) {
      const comment = extractTsComment(scriptText, scriptCommentState);
      if (comment) checkTerms(file, line, comment);
    }
  });
}

walk(root);

if (violations.length > 0) {
  console.error(violations.join('\n'));
  console.error(`\n发现 ${violations.length} 处界面令牌/术语违规。`);
  process.exit(1);
}
console.log('界面令牌与术语检查通过。');
