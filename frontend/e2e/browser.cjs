const path = require('node:path');
const { mkdirSync } = require('node:fs');

const home = path.join(__dirname, 'runtime');
mkdirSync(home, { recursive: true, mode: 0o700 });
const env = {
  HOME: home, TMPDIR: home, XDG_CACHE_HOME: path.join(home, 'cache'),
  XDG_CONFIG_HOME: path.join(home, 'config'), PATH: '/usr/bin:/bin', LANG: 'C.UTF-8',
};
Object.assign(process.env, env);
const { chromium } = require('playwright');

function launch() {
  return chromium.launch({
    headless: true,
    executablePath: process.env.CHROME_PATH || '/usr/bin/google-chrome',
    env,
  });
}
module.exports = { launch };

async function smoke() {
  const browser = await launch();
  try {
    const page = await browser.newPage({ locale: 'zh-CN', viewport: { width: 520, height: 140 } });
    await page.setContent(`<!doctype html><html lang="zh-CN"><meta charset="utf-8">
      <body style="font:32px 'Noto Sans CJK SC'; margin:24px">
      <span>中文渲染测试</span><br>小学数学：三乘四等于十二。</body></html>`);
    await page.evaluate(() => document.fonts.ready);
    const cdp = await page.context().newCDPSession(page);
    await cdp.send('DOM.enable');
    await cdp.send('CSS.enable');
    const { root } = await cdp.send('DOM.getDocument');
    const { nodeId } = await cdp.send('DOM.querySelector', { nodeId: root.nodeId, selector: 'span' });
    const { fonts } = await cdp.send('CSS.getPlatformFontsForNode', { nodeId });
    const output = path.join(__dirname, 'zh.png');
    await page.screenshot({ path: output });
    console.log(browser.version(), fonts, output);
    if (!fonts.some(f => f.familyName === 'Noto Sans CJK SC' && f.glyphCount >= 6)) {
      throw new Error('中文字体检查失败');
    }
  } finally {
    await browser.close();
  }
}
if (require.main === module) smoke().catch(error => { console.error(error); process.exitCode = 1; });
