// 令牌与术语守卫的夹具测试：在临时目录写入最小前端源码，调用同一 CLI 验证退出码与输出。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const scriptPath = fileURLToPath(new URL('./check-ui-tokens.mjs', import.meta.url));

function runGuard(files) {
  const dir = mkdtempSync(join(tmpdir(), 'ui-tokens-'));
  try {
    for (const [name, content] of Object.entries(files)) {
      const full = join(dir, name);
      mkdirSync(dirname(full), { recursive: true });
      writeFileSync(full, content, 'utf8');
    }
    const result = spawnSync(process.execPath, [scriptPath, dir], { encoding: 'utf8' });
    return { status: result.status, stdout: result.stdout, stderr: result.stderr };
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

test('单行 style 块只检查样式本身，后续模板内容不误判为样式', () => {
  const result = runGuard({
    'Demo.vue': [
      '<style scoped>.box { color: var(--text); }</style>',
      '<template>',
      '  <div>#fff 只是普通文本</div>',
      '</template>',
      '',
    ].join('\n'),
  });
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /检查通过/);
});

test('多个 style 块分别识别，后一个块中的字面色值仍被拦截', () => {
  const result = runGuard({
    'Demo.vue': [
      '<style scoped>.a { color: var(--text); }</style>',
      '<template><div>普通文本</div></template>',
      '<style>',
      '.b { color: #123456; }',
      '</style>',
      '',
    ].join('\n'),
  });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /Demo\.vue:4:/);
  assert.match(result.stderr, /字面色值/);
});

test('模板内联 style 属性中的字面色值被拦截', () => {
  const result = runGuard({
    'Demo.vue': [
      '<template>',
      '  <div style="color: #ff0000">文本</div>',
      '</template>',
      '',
    ].join('\n'),
  });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /Demo\.vue:2:/);
  assert.match(result.stderr, /字面色值/);
});

test('TypeScript 普通字符串中的「卡片」不误报', () => {
  const result = runGuard({
    'labels.ts': ["export const label = '卡片';", 'export const tpl = `卡片`;', ''].join('\n'),
  });
  assert.equal(result.status, 0, result.stderr);
});

test('TypeScript 注释中的「卡片」仍被拦截', () => {
  const result = runGuard({
    'labels.ts': ['// 这里展示卡片', 'export const ok = 1;', ''].join('\n'),
  });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /labels\.ts:1:/);
  assert.match(result.stderr, /卡片/);
});

test('Vue 模板文案中的「卡片」仍被拦截', () => {
  const result = runGuard({
    'Demo.vue': ['<template>', '  <section>卡片标题</section>', '</template>', ''].join('\n'),
  });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /Demo\.vue:2:/);
  assert.match(result.stderr, /卡片/);
});

test('Vue script setup 中 TypeScript 普通字符串的「卡片」不误报', () => {
  const result = runGuard({
    'Demo.vue': [
      '<template><div>普通文本</div></template>',
      '<script setup lang="ts">',
      "const label = '卡片';",
      '</script>',
      '',
    ].join('\n'),
  });
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /检查通过/);
});

test('Vue 单行 script 中 TypeScript 普通字符串的「卡片」不误报', () => {
  const result = runGuard({
    'Demo.vue': [
      '<template><div>普通文本</div></template>',
      '<script setup lang="ts">const label = \'卡片\';</script>',
      '',
    ].join('\n'),
  });
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /检查通过/);
});

test('Vue script setup 注释中的「卡片」仍被拦截', () => {
  const result = runGuard({
    'Demo.vue': [
      '<template><div>普通文本</div></template>',
      '<script setup lang="ts">',
      '// 卡片',
      'const label = 1;',
      '</script>',
      '',
    ].join('\n'),
  });
  assert.equal(result.status, 1);
  assert.match(result.stderr, /Demo\.vue:3:/);
  assert.match(result.stderr, /卡片/);
});

test('合法令牌定义与引用通过', () => {
  const result = runGuard({
    'styles.css': [':root {', '  --brand: #00796b;', '}', ''].join('\n'),
    'Demo.vue': [
      '<template>',
      '  <div style="color: var(--brand)">文本</div>',
      '</template>',
      '<style scoped>',
      '.box { background: var(--brand); }',
      '</style>',
      '',
    ].join('\n'),
  });
  assert.equal(result.status, 0, result.stderr);
});
