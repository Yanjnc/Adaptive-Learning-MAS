const assert = require('node:assert/strict');
const path = require('node:path');
const { launch } = require('./browser.cjs');

const BASE = process.env.BASE_URL || 'http://127.0.0.1:5173/';
const TUTOR_TEXT = '先看看个位相加够不够十，再把十位算清楚。你可以先说说第一步。';

function solve(stem) {
  const m = stem.match(/(\d+)\s*\+\s*(\d+)\s*=\s*\?/);
  if (m) return Number(m[1]) + Number(m[2]);
  const s = stem.match(/(\d+)\s*-\s*(\d+)\s*=\s*\?/);
  if (s) return Number(s[1]) - Number(s[2]);
  throw new Error(`unrecognized stem: ${stem}`);
}

async function waitReady(page) {
  await page.waitForSelector('.sheet .stem', { timeout: 15000 });
  return (await page.locator('.sheet .stem').innerText()).trim();
}

async function waitTutorDone(page) {
  await page.waitForFunction(
    (text) => {
      const bubbles = [...document.querySelectorAll('.chat .bubble.tutor:not(.greeting)')];
      return bubbles.some((b) => b.textContent.includes(text)) && !document.querySelector('.reply-state');
    },
    TUTOR_TEXT,
    { timeout: 15000 },
  );
  await page.waitForFunction(
    () => document.querySelector('.companion .sr-only[role=status]')?.textContent?.trim() === '小芽回复完成。',
    undefined,
    { timeout: 5000 },
  );
}

(async () => {
  const browser = await launch();
  try {
    // ================= Desktop wrong flow, two questions, steps, Tutor target, switch while streaming =================
    {
      const ctx = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1440, height: 900 } });
      const page = await ctx.newPage();
      const errors = [];
      page.on('pageerror', (e) => errors.push(String(e)));
      await page.goto(BASE);
      const stem1 = await waitReady(page);
      const wrong1 = String(solve(stem1) + 1);

      // 空白不可提交
      assert.equal(await page.locator('.primary-btn').isDisabled(), true);
      await page.locator('#answer-input').fill(wrong1);
      await page.locator('.primary-btn').click();
      await page.waitForSelector('.feedback.wrong', { timeout: 15000 });

      // 答错反馈：保留原题面、作答与题号；不自动公开步骤
      assert.equal(await page.locator('.sheet .stem').innerText(), stem1);
      assert.equal(await page.locator('#answer-input').inputValue(), wrong1);
      assert.equal(await page.locator('#answer-input').getAttribute('readonly'), '');
      assert.equal((await page.locator('.q-label').innerText()).trim(), '第 1 题');
      const fb1 = await page.locator('.feedback.wrong').innerText();
      assert.ok(fb1.includes('答错了'));
      assert.ok(fb1.includes('你填了 ' + wrong1));
      assert.equal(await page.locator('.feedback .steps').count(), 0);
      assert.equal(await page.evaluate(() => document.activeElement?.className?.includes('feedback')), true);

      // Tutor 自动引导：目标为第 1 题，等待/流式/完成提示可见
      const target1 = await page.locator('.tutor-target').innerText();
      assert.ok(target1.includes('第 1 题') && target1.includes(stem1));
      await page.waitForSelector('.streaming-bubble, .reply-state', { timeout: 5000 }).catch(() => {});
      await waitTutorDone(page);
      assert.ok((await page.locator('.chat').innerText()).includes(TUTOR_TEXT));
      assert.equal((await page.locator('.companion .sr-only[role=status]').innerText()).trim(), '小芽回复完成。');
      // 自动引导完成后仍指向第 1 题
      assert.ok((await page.locator('.tutor-target').innerText()).includes(stem1));

      // 主动查看步骤：按第 1 题取回，可收起
      await page.locator('.steps-toggle').click();
      await page.waitForSelector('.feedback .steps');
      const steps1 = (await page.locator('.feedback .steps').innerText()).trim();
      assert.ok(steps1.includes('解题步骤') && steps1.length > 10);
      await page.locator('.steps-toggle').click();
      assert.equal(await page.locator('.feedback .steps').count(), 0);

      // 追问：开始流式后立刻切题，旧片段不得混入新题
      await page.locator('.tutor-inp').fill('怎么检查？');
      await page.locator('.send-btn').click();
      await page.waitForSelector('.streaming-bubble', { timeout: 5000 });
      await page.locator('.primary-btn').click();
      await page.waitForFunction((old) => document.querySelector('.sheet .stem')?.innerText !== old, stem1);
      const stem2 = await waitReady(page);
      assert.notEqual(stem2, stem1);
      assert.equal((await page.locator('.q-label').innerText()).trim(), '第 2 题');
      assert.equal(await page.locator('#answer-input').inputValue(), '');
      assert.equal(await page.evaluate(() => document.activeElement?.id), 'answer-input');
      assert.equal(await page.locator('.feedback').count(), 0);
      // 等过旧流的剩余时长，确认新题对话没有旧片段
      await page.waitForTimeout(2400);
      const chat2 = await page.locator('.chat').innerText();
      assert.ok(!chat2.includes(TUTOR_TEXT), 'old tutor text leaked into new question');
      assert.equal(await page.locator('.streaming-bubble').count(), 0);
      const target2 = await page.locator('.tutor-target').innerText();
      assert.ok(target2.includes('第 2 题') && target2.includes(stem2));

      // 第二题答错：反馈/步骤/Tutor 都指向第二题
      const wrong2 = String(solve(stem2) + 1);
      await page.locator('#answer-input').fill(wrong2);
      await page.locator('.primary-btn').click();
      await page.waitForSelector('.feedback.wrong');
      const fb2 = await page.locator('.feedback.wrong').innerText();
      assert.ok(fb2.includes('第 2 题') && fb2.includes('你填了 ' + wrong2));
      assert.ok(!fb2.includes(stem1));
      assert.equal(await page.locator('.feedback .steps').count(), 0);
      await waitTutorDone(page);
      assert.ok((await page.locator('.tutor-target').innerText()).includes(stem2));
      await page.locator('.steps-toggle').click();
      await page.waitForSelector('.feedback .steps');
      const steps2 = (await page.locator('.feedback .steps').innerText()).trim();
      assert.notEqual(steps2, steps1);
      assert.ok(!steps2.includes(stem1));
      await page.screenshot({ path: path.join(__dirname, 'practice25-desktop-wrong.png'), fullPage: true });
      assert.deepEqual(errors, []);
      await ctx.close();
    }

    // ================= Mobile wrong flow, sheet focus, large font, soft keyboard =================
    {
      const ctx = await browser.newContext({ locale: 'zh-CN', viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
      const page = await ctx.newPage();
      await page.goto(BASE);
      const stem = await waitReady(page);
      const wrong = String(solve(stem) + 1);
      await page.locator('#answer-input').fill(wrong);
      await page.locator('.primary-btn').click();
      await page.waitForSelector('.feedback.wrong');
      // 反馈就近打开 Tutor 面板，焦点落在返回按钮
      assert.equal(await page.locator('.tutor-trigger').isVisible(), true);
      await page.locator('.tutor-trigger').click();
      await page.waitForSelector('.companion.sheet-open');
      assert.equal(await page.evaluate(() => document.activeElement?.className?.includes('back-btn')), true);
      assert.ok((await page.locator('.companion.sheet-open .tutor-target').innerText()).includes(stem));
      // 等待自动引导在面板中可见
      await waitTutorDone(page);
      assert.ok((await page.locator('.companion.sheet-open .chat').innerText()).includes(TUTOR_TEXT));
      await page.screenshot({ path: path.join(__dirname, 'practice25-mobile-tutor-wrong.png'), fullPage: false });
      // Escape 关闭并返回触发按钮
      await page.keyboard.press('Escape');
      await page.waitForFunction(() => !document.querySelector('.companion.sheet-open'));
      assert.equal(await page.evaluate(() => document.activeElement?.className?.includes('tutor-trigger')), true);
      // 再次打开，Tab 焦点留在面板内，返回按钮关闭后焦点回到触发按钮
      await page.locator('.tutor-trigger').click();
      await page.waitForSelector('.companion.sheet-open');
      for (let i = 0; i < 8; i += 1) {
        await page.keyboard.press('Tab');
        const inside = await page.evaluate(() => !!document.activeElement?.closest('.companion.sheet-open'));
        assert.equal(inside, true, 'focus escaped mobile tutor sheet');
      }
      await page.locator('.companion.sheet-open .back-btn').click();
      await page.waitForFunction(() => !document.querySelector('.companion.sheet-open'));
      assert.equal(await page.evaluate(() => document.activeElement?.className?.includes('tutor-trigger')), true);

      // 最大字号 + 软键盘矮视口
      await page.locator('.tool-btn[aria-label="字号"]').click();
      await page.locator('.menu-pop .seg button', { hasText: '大' }).click();
      assert.equal(await page.evaluate(() => document.documentElement.dataset.fs), 'l');
      await page.setViewportSize({ width: 390, height: 520 });
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.ok(overflow <= 1, `mobile large font overflow ${overflow}`);
      // 练习区可读题与继续操作
      assert.equal(await page.locator('.sheet .stem').isVisible(), true);
      assert.equal(await page.locator('.primary-btn').isVisible(), true);
      await page.locator('.tutor-trigger').click();
      await page.waitForSelector('.companion.sheet-open');
      assert.equal(await page.locator('.companion.sheet-open .tutor-inp').isVisible(), true);
      assert.equal(await page.locator('.companion.sheet-open .send-btn').isVisible(), true);
      await page.locator('.companion.sheet-open .tutor-inp').fill('下一步怎么做？');
      assert.equal(await page.locator('.companion.sheet-open .send-btn').isDisabled(), false);
      await page.locator('.companion.sheet-open .send-btn').click();
      await page.waitForSelector('.companion.sheet-open .streaming-bubble', { timeout: 5000 });
      await page.screenshot({ path: path.join(__dirname, 'practice25-mobile-large-keyboard.png'), fullPage: false });
      await ctx.close();
    }

    // ================= Reduced motion + stream entry/a11y announcements =================
    {
      const ctx = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1280, height: 860 }, reducedMotion: 'reduce' });
      const page = await ctx.newPage();
      await page.goto(BASE);
      const stem = await waitReady(page);
      // 先答对，避免自动引导干扰手动提问观察
      await page.locator('#answer-input').fill(String(solve(stem)));
      await page.locator('.primary-btn').click();
      await page.waitForSelector('.feedback.ok');
      await page.evaluate(() => {
        const status = document.querySelector('.companion .sr-only[role=status]');
        window.__statusChanges = [];
        window.__streamNodes = 0;
        const obs = new MutationObserver(() => window.__statusChanges.push(status.textContent.trim()));
        obs.observe(status, { childList: true, characterData: true, subtree: true });
        const chat = document.querySelector('.chat');
        const obs2 = new MutationObserver((records) => {
          for (const rec of records) {
            for (const node of rec.addedNodes) {
              if (node.nodeType === 1 && node.classList?.contains('streaming-bubble')) window.__streamNodes += 1;
            }
          }
        });
        obs2.observe(chat, { childList: true, subtree: true });
      });
      await page.locator('.tutor-inp').fill('怎么检查？');
      await page.locator('.send-btn').click();
      await page.waitForSelector('.streaming-bubble', { timeout: 5000 });
      const motion = await page.evaluate(() => {
        const bubble = document.querySelector('.streaming-bubble');
        const cursor = document.querySelector('.cursor');
        return {
          bubble: bubble ? getComputedStyle(bubble).animationName : null,
          cursor: cursor ? getComputedStyle(cursor).animationName : null,
          status: document.querySelector('.companion .sr-only[role=status]').textContent.trim(),
        };
      });
      assert.equal(motion.bubble, 'none');
      assert.equal(motion.cursor, 'none');
      await waitTutorDone(page);
      const observed = await page.evaluate(() => ({ changes: window.__statusChanges, streamNodes: window.__streamNodes }));
      assert.ok(observed.streamNodes <= 1, `streaming bubble re-created ${observed.streamNodes} times`);
      assert.ok(observed.changes.length <= 3, `status changed per chunk: ${JSON.stringify(observed.changes)}`);
      assert.ok(observed.changes.includes('小芽正在回复…'));
      assert.ok(observed.changes.includes('小芽回复完成。'));
      await ctx.close();
    }

    // ================= Auto guidance failure + retry =================
    {
      const ctx = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1280, height: 860 } });
      const page = await ctx.newPage();
      let streams = 0;
      await page.route('**/api/tutor/stream', async (route) => {
        if (route.request().method() === 'POST') {
          streams += 1;
          if (streams === 1) return route.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"boom"}' });
        }
        return route.continue();
      });
      await page.goto(BASE);
      const stem = await waitReady(page);
      await page.locator('#answer-input').fill(String(solve(stem) + 1));
      await page.locator('.primary-btn').click();
      await page.waitForSelector('.feedback.wrong');
      await page.waitForSelector('.tutor-error', { timeout: 8000 });
      assert.ok((await page.locator('.tutor-error').innerText()).length > 0);
      assert.equal(await page.locator('.retry-btn').isVisible(), true);
      await page.locator('.retry-btn').click();
      await waitTutorDone(page);
      assert.equal(streams, 2);
      assert.equal(await page.locator('.tutor-error').count(), 0);
      await ctx.close();
    }

    // ================= Degraded Tutor note =================
    {
      const ctx = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1280, height: 860 } });
      const page = await ctx.newPage();
      await page.route('**/api/tutor*', async (route) => {
        if (route.request().method() === 'GET') {
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify([{ role: 'tutor', text: '备用提示：先把相同数位对齐。', degraded: true, created_at: '2026-12-20T00:00:00Z' }]),
          });
        }
        return route.continue();
      });
      await page.goto(BASE);
      await waitReady(page);
      const notes = await page.locator('.companion .degraded-note').allInnerTexts();
      assert.ok(notes.some((n) => n.includes('AI 讲解暂时连不上')));
      await ctx.close();
    }

    // ================= Wrong-answer steps unavailable =================
    {
      const ctx = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1280, height: 860 } });
      const page = await ctx.newPage();
      await page.route('**/api/answers', async (route) => {
        if (route.request().method() === 'POST') {
          return route.fulfill({ status: 200, contentType: 'application/json', body: '{"correct":false}' });
        }
        return route.continue();
      });
      await page.route('**/api/questions/*/solution', async (route) => {
        return route.fulfill({ status: 404, contentType: 'application/json', body: '{"detail":"找不到这道题"}' });
      });
      await page.route('**/api/tutor/stream', async (route) => route.fulfill({ status: 500, body: '{}' }));
      await page.goto(BASE);
      const stem = await waitReady(page);
      await page.locator('#answer-input').fill('999');
      await page.locator('.primary-btn').click();
      await page.waitForSelector('.feedback.wrong');
      await page.locator('.steps-toggle').click();
      await page.waitForSelector('.feedback .error');
      assert.ok((await page.locator('.feedback .error').innerText()).includes('找不到这道题'));
      assert.equal(await page.locator('.feedback .steps').count(), 0);
      await ctx.close();
    }

    // ================= Keyboard reaches key controls on desktop =================
    {
      const ctx = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1280, height: 860 } });
      const page = await ctx.newPage();
      await page.goto(BASE);
      await waitReady(page);
      await page.locator('#answer-input').fill('6');
      const seen = new Set();
      for (let i = 0; i < 40; i += 1) {
        await page.keyboard.press('Tab');
        const key = await page.evaluate(() => {
          const el = document.activeElement;
          if (!el) return '';
          return el.id || el.className || el.tagName;
        });
        seen.add(key);
      }
      assert.ok([...seen].some((k) => k.includes('answer-input')), 'answer input not reachable by keyboard');
      assert.ok([...seen].some((k) => k.includes('primary-btn')), 'primary action not reachable by keyboard');
      assert.ok([...seen].some((k) => k.includes('tutor-trigger')), 'tutor trigger not reachable by keyboard');
      await ctx.close();
    }

    console.log('check25 OK');
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exitCode = 1; });
