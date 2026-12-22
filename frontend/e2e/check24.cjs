const assert = require('node:assert/strict');
const path = require('node:path');
const { launch } = require('./browser.cjs');

const BASE = process.env.BASE_URL || 'http://127.0.0.1:5173/';

function answerOf(stem) {
  const m = stem.match(/(\d+)\s*\+\s*(\d+)\s*=\s*\?/);
  if (m) return String(Number(m[1]) + Number(m[2]));
  const sub = stem.match(/(\d+)\s*-\s*(\d+)\s*=\s*\?/);
  if (sub) return String(Number(sub[1]) - Number(sub[2]));
  throw new Error(`unrecognized stem: ${stem}`);
}

async function waitReady(page) {
  await page.waitForSelector('.sheet .stem', { timeout: 15000 });
  const stem = (await page.locator('.sheet .stem').innerText()).trim();
  return stem;
}

(async () => {
  const browser = await launch();
  try {
    // ---------- Desktop correct flow ----------
    const context = await browser.newContext({ locale: 'zh-CN', viewport: { width: 1440, height: 900 } });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await page.goto(BASE);
    const stem1 = await waitReady(page);
    assert.ok(await page.locator('.sheet .q-label').innerText().then(t => t.includes('第 1 题')));
    assert.equal(await page.locator('.sheet .stem').innerText(), stem1);
    // 新知识点默认展开例题（若例题可用）
    if (await page.locator('.example-btn').count()) {
      assert.equal(await page.locator('.example-btn').getAttribute('aria-expanded'), 'true');
    }
    // 空白不可提交
    assert.equal(await page.locator('.primary-btn').isDisabled(), true);
    // 填错答案 -> 答对流程需要答对；先测试提交等待与答对
    await page.locator('#answer-input').fill(answerOf(stem1));
    assert.equal(await page.locator('.primary-btn').isDisabled(), false);
    // 重复点击只发一次请求：拦截统计 POST /api/answers
    let answerPosts = 0;
    page.on('request', (req) => { if (req.url().endsWith('/api/answers') && req.method() === 'POST') answerPosts += 1; });
    const progressAfterAnswer = page.waitForResponse(
      (res) => res.url().endsWith('/api/progress') && res.request().method() === 'GET',
      { timeout: 5000 },
    );
    await page.locator('.primary-btn').click();
    await page.waitForSelector('.feedback.ok', { timeout: 15000 });
    await progressAfterAnswer;
    assert.equal(answerPosts, 1);
    // 答对后保留原题与答案，直到继续
    assert.equal(await page.locator('.sheet .stem').innerText(), stem1);
    assert.equal(await page.locator('.q-label').innerText(), '第 1 题');
    assert.equal(await page.locator('#answer-input').inputValue(), answerOf(stem1));
    assert.equal(await page.locator('#answer-input').getAttribute('readonly'), '');
    const fb = await page.locator('.feedback.ok').innerText();
    assert.ok(fb.includes('答对了！'));
    assert.ok(fb.includes('解题步骤'));
    assert.ok(fb.includes('你的答案'));
    // 焦点落在反馈区
    assert.equal(await page.evaluate(() => document.activeElement?.className?.includes('feedback')), true);
    // Tutor 面板显示题号与题面
    const tutorTarget = await page.locator('.tutor-target').innerText();
    assert.ok(tutorTarget.includes('第 1 题'));
    assert.ok(tutorTarget.includes(stem1));
    // 继续下一题：新题、答案清空、焦点到输入框
    await page.locator('.primary-btn').click();
    await page.waitForSelector('.sheet .stem', { timeout: 15000 });
    const stem2 = await waitReady(page);
    assert.notEqual(stem2, stem1);
    assert.equal(await page.locator('.q-label').innerText(), '第 2 题');
    assert.equal(await page.locator('#answer-input').inputValue(), '');
    assert.equal(await page.evaluate(() => document.activeElement?.id), 'answer-input');
    assert.equal(await page.locator('.feedback').count(), 0);
    assert.ok((await page.locator('.sheet').getAttribute('class')).includes('enter'));
    // 导航：当前页 aria-current
    assert.equal(await page.locator('.site-nav [aria-current="page"]').innerText().then(t => t.trim()), '练习');
    await page.locator('.site-nav button', { hasText: '学习分析' }).click();
    await page.waitForSelector('.page-title', { timeout: 5000 });
    assert.equal(await page.locator('.site-nav [aria-current="page"]').innerText().then(t => t.trim()), '学习分析');
    await page.waitForFunction(() => document.activeElement?.classList?.contains('page-title'));
    // 账号菜单保留设置/账号/指导者端
    await page.locator('.account-btn').click();
    const menuText = await page.locator('.account-pop').innerText();
    for (const label of ['设置', '登录 / 注册', '指导者端']) assert.ok(menuText.includes(label), `menu missing ${label}`);
    await page.keyboard.press('Escape');
    assert.equal(await page.evaluate(() => document.activeElement?.getAttribute('aria-label')), '匿名学习者');
    // 字号菜单切换：选完后菜单关闭并把焦点还给触发按钮
    await page.locator('.tool-btn[aria-label="字号"]').click();
    await page.locator('.menu-pop .seg button', { hasText: '大' }).click();
    assert.equal(await page.evaluate(() => document.documentElement.dataset.fs), 'l');
    assert.equal(await page.locator('.menu-pop').count(), 0);
    assert.equal(await page.evaluate(() => document.activeElement?.getAttribute('aria-label')), '字号');
    await page.locator('.tool-btn[aria-label="字号"]').click();
    await page.locator('.menu-pop .seg button', { hasText: '标准' }).click();
    // 回到练习
    await page.locator('.site-nav button', { hasText: '练习' }).click();
    await waitReady(page);
    await page.waitForFunction(() => document.activeElement?.tagName === 'H1');
    await page.screenshot({ path: path.join(__dirname, 'practice24-desktop.png'), fullPage: true });

    // ---------- Mobile correct flow + Tutor sheet ----------
    const mobile = await browser.newContext({ locale: 'zh-CN', viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
    const mpage = await mobile.newPage();
    mpage.on('pageerror', (e) => errors.push(String(e)));
    await mpage.goto(BASE);
    const mstem1 = await waitReady(mpage);
    const overflow = await mpage.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow <= 1, `mobile horizontal overflow ${overflow}`);
    // 打开手机 Tutor 面板：焦点落在返回按钮，关闭后回到触发按钮
    await mpage.locator('.tutor-trigger').click();
    await mpage.waitForSelector('.companion.sheet-open', { timeout: 5000 });
    assert.equal(await mpage.evaluate(() => document.activeElement?.className?.includes('back-btn')), true);
    assert.equal(await mpage.locator('.site-header').getAttribute('inert'), '');
    assert.equal(await mpage.locator('.sheet').getAttribute('inert'), '');
    assert.ok((await mpage.locator('.companion.sheet-open .tutor-target').innerText()).includes(mstem1));
    await mpage.screenshot({ path: path.join(__dirname, 'practice24-mobile-tutor.png'), fullPage: false });
    await mpage.locator('.companion.sheet-open .back-btn').click();
    await mpage.waitForSelector('.companion.sheet-open', { state: 'detached', timeout: 5000 }).catch(() => {});
    assert.equal(await mpage.locator('.companion.sheet-open').count(), 0);
    assert.equal(await mpage.locator('.site-header').getAttribute('inert'), null);
    assert.equal(await mpage.locator('.sheet').getAttribute('inert'), null);
    assert.equal(await mpage.evaluate(() => document.activeElement?.className?.includes('tutor-trigger')), true);
    // 提交答对
    await mpage.locator('#answer-input').fill(answerOf(mstem1));
    await mpage.locator('.primary-btn').click();
    await mpage.waitForSelector('.feedback.ok', { timeout: 15000 });
    assert.ok((await mpage.locator('.feedback.ok').innerText()).includes('答对了！'));
    await mpage.screenshot({ path: path.join(__dirname, 'practice24-mobile-correct.png'), fullPage: true });
    // 软键盘/矮视口下主要控件仍可到达
    await mpage.setViewportSize({ width: 390, height: 520 });
    const overflow2 = await mpage.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    assert.ok(overflow2 <= 1, `mobile landscape overflow ${overflow2}`);
    assert.equal(await mpage.locator('.primary-btn').isVisible(), true);

    assert.deepEqual(errors, []);
    console.log('check24 OK', { stem1, stem2, mstem1 });
  } finally {
    await browser.close();
  }
})().catch((e) => { console.error(e); process.exitCode = 1; });
