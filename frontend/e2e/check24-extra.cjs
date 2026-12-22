const assert = require('node:assert/strict');
const path = require('node:path');
const { launch } = require('./browser.cjs');

const BASE = process.env.BASE_URL || 'http://127.0.0.1:5173/';

(async () => {
  const browser = await launch();
  try {
    // ---------- Submit failure keeps answer and allows retry ----------
    {
      const ctx = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1280, height: 860 } });
      const page = await ctx.newPage();
      let posts = 0;
      await page.route('**/api/answers', async (route) => {
        if (route.request().method() === 'POST') {
          posts += 1;
          if (posts === 1) return route.fulfill({ status: 500, contentType: 'application/json', body: '{"detail":"boom"}' });
        }
        return route.continue();
      });
      await page.goto(BASE);
      await page.waitForSelector('.sheet .stem');
      const stem = (await page.locator('.sheet .stem').innerText()).trim();
      const m = stem.match(/(\d+)\s*\+\s*(\d+)/);
      const ans = String(Number(m[1]) + Number(m[2]));
      await page.locator('#answer-input').fill(ans);
      await page.locator('.primary-btn').click();
      await page.waitForSelector('.status-line');
      assert.ok((await page.locator('.status-line').innerText()).includes('提交失败（500）'));
      assert.equal(await page.locator('#answer-input').inputValue(), ans);
      assert.equal(await page.locator('#answer-input').isDisabled(), false);
      assert.equal(await page.locator('.primary-btn').isDisabled(), false);
      await page.locator('.primary-btn').click();
      await page.waitForSelector('.feedback.ok', { timeout: 15000 });
      assert.equal(posts, 2);
      await ctx.close();
    }

    // ---------- 409 expired refetches and clears old answer ----------
    {
      const ctx = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1280, height: 860 } });
      const page = await ctx.newPage();
      let qCalls = 0;
      let posts = 0;
      await page.route('**/api/question', async (route) => {
        qCalls += 1;
        if (qCalls === 2) {
          return route.fulfill({
            status: 200,
            contentType: 'application/json',
            body: JSON.stringify({ id: 'fake-new-q', knowledge_point: { id: 'add-within-10', name: '10以内加法' }, stem: '7 + 5 = ?', difficulty: 'medium', degraded: true }),
          });
        }
        return route.continue();
      });
      await page.route('**/api/answers', async (route) => {
        if (route.request().method() === 'POST') {
          posts += 1;
          return route.fulfill({ status: 409, contentType: 'application/json', body: '{"detail":"这题已翻页"}' });
        }
        return route.continue();
      });
      await page.goto(BASE);
      await page.waitForSelector('.sheet .stem');
      const oldStem = (await page.locator('.sheet .stem').innerText()).trim();
      await page.locator('#answer-input').fill('999');
      await page.locator('.primary-btn').click();
      await page.waitForSelector('.sheet .stem');
      await page.waitForFunction((old) => document.querySelector('.sheet .stem')?.innerText !== old, oldStem);
      assert.equal((await page.locator('.sheet .stem').innerText()).trim(), '7 + 5 = ?');
      assert.equal(await page.locator('#answer-input').inputValue(), '');
      assert.equal(await page.locator('.q-label').innerText(), '第 2 题');
      assert.ok((await page.locator('.status-line').innerText()).includes('已经翻页'));
      assert.equal(posts, 1);
      assert.equal(await page.evaluate(() => document.activeElement?.id), 'answer-input');
      await ctx.close();
    }

    // ---------- Old question without solution shows honest note ----------
    {
      const ctx = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1280, height: 860 } });
      const page = await ctx.newPage();
      await page.route('**/api/answers', async (route) => {
        if (route.request().method() === 'POST') {
          return route.fulfill({ status: 200, contentType: 'application/json', body: '{"correct":true}' });
        }
        return route.continue();
      });
      await page.goto(BASE);
      await page.waitForSelector('.sheet .stem');
      await page.locator('#answer-input').fill('6');
      await page.locator('.primary-btn').click();
      await page.waitForSelector('.feedback.ok');
      const fb = await page.locator('.feedback.ok').innerText();
      assert.ok(fb.includes('没有留下解题步骤'));
      assert.equal(await page.locator('.feedback.ok .steps').count(), 0);
      await ctx.close();
    }

    // ---------- Duplicate submit blocked while pending ----------
    {
      const ctx = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1280, height: 860 } });
      const page = await ctx.newPage();
      let posts = 0;
      await page.route('**/api/answers', async (route) => {
        if (route.request().method() === 'POST') {
          posts += 1;
          await new Promise((r) => setTimeout(r, 350));
          return route.continue();
        }
        return route.continue();
      });
      await page.goto(BASE);
      await page.waitForSelector('.sheet .stem');
      const stem = (await page.locator('.sheet .stem').innerText()).trim();
      const m = stem.match(/(\d+)\s*\+\s*(\d+)/);
      const ans = String(Number(m[1]) + Number(m[2]));
      await page.locator('#answer-input').fill(ans);
      await page.locator('.primary-btn').click();
      await page.waitForFunction(() => document.querySelector('.primary-btn')?.textContent?.includes('正在提交'));
      assert.equal(await page.locator('#answer-input').isDisabled(), true);
      await page.locator('.primary-btn').evaluate((el) => el.click());
      await page.locator('#answer-input').press('Enter').catch(() => {});
      await page.waitForSelector('.feedback.ok', { timeout: 15000 });
      assert.equal(posts, 1);
      await ctx.close();
    }

    // ---------- Reduced motion + large font + 320px ----------
    {
      const ctx = await browser.newContext({ locale: 'zh-CN', viewport: { width: 320, height: 700 }, reducedMotion: 'reduce' });
      const page = await ctx.newPage();
      await page.goto(BASE);
      await page.waitForSelector('.sheet .stem');
      // large font via menu
      await page.locator('.tool-btn[aria-label="字号"]').click();
      await page.locator('.menu-pop .seg button', { hasText: '大' }).click();
      assert.equal(await page.evaluate(() => document.documentElement.dataset.fs), 'l');
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.ok(overflow <= 1, `320 large font overflow ${overflow}`);
      const stem = (await page.locator('.sheet .stem').innerText()).trim();
      const m = stem.match(/(\d+)\s*\+\s*(\d+)/);
      const ans = String(Number(m[1]) + Number(m[2]));
      await page.locator('#answer-input').fill(ans);
      await page.locator('.primary-btn').click();
      await page.waitForSelector('.feedback.ok');
      const anim = await page.locator('.feedback.ok').evaluate((el) => getComputedStyle(el).animationName);
      assert.equal(anim, 'none');
      assert.equal(await page.evaluate(() => document.activeElement?.className?.includes('feedback')), true);
      await page.screenshot({ path: path.join(__dirname, 'practice24-320-large-reduced.png'), fullPage: true });
      await ctx.close();
    }

    // ---------- Navigation destinations preserved ----------
    {
      const ctx = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1280, height: 860 } });
      const page = await ctx.newPage();
      await page.goto(BASE);
      await page.waitForSelector('.sheet .stem');
      await page.locator('.account-btn').click();
      await page.locator('.account-pop button', { hasText: '设置' }).click();
      await page.waitForSelector('.page-title');
      assert.equal((await page.locator('.page-title').innerText()).trim(), '设置');
      await page.locator('.account-btn').click();
      await page.locator('.account-pop button', { hasText: '登录 / 注册' }).click();
      assert.equal((await page.locator('.page-title').innerText()).trim(), '账号');
      await page.locator('.account-btn').click();
      await page.locator('.account-pop button', { hasText: '指导者端' }).click();
      await page.waitForSelector('.guide-app, .btn', { timeout: 5000 });
      // 返回学习者端
      const back = page.locator('button', { hasText: '返回学习者端' });
      if (await back.count()) await back.click();
      // 沉浸入口仍由只读 URL 参数进入，不新增菜单开关或改写 URL
      await page.goto(BASE + '?immersive=1');
      await page.waitForSelector('.sheet .stem');
      assert.equal(await page.locator('.site-nav').count(), 0);
      assert.equal(await page.locator('.summary-blk').count(), 0);
      assert.equal(await page.locator('.example-btn').count(), 0);
      await ctx.close();
    }

    console.log('check24-extra OK');
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exitCode = 1; });
