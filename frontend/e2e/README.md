# 练习页浏览器走查夹具

用真实 Chromium 验证第三阶段练习页（#24/#25）的桌面与手机动线、键盘焦点、减少动态效果、慢速流式与无 key 降级。夹具在独立 Node 进程里运行，使用 `playwright` 驱动系统 Chrome。

## 准备

```sh
cd frontend/e2e
npm ci
```

默认使用 `/usr/bin/google-chrome`；其他路径用 `CHROME_PATH=/path/to/chrome` 覆盖。

## 启动前后端

在仓库根目录开两个终端（worktree 内没有 `.venv` 时用主检出的 Python）：

```sh
# 后端：用慢速流式夹具，独立临时库
cd backend
PYTHONPATH=../frontend/e2e ADAPTIVE_MATH_DB=/tmp/practice-check.sqlite3 \
  .venv/bin/python -m uvicorn slow_backend_25:app --host 127.0.0.1 --port 8000

# 前端开发服务（代理 /api 到 8000）
cd frontend
npm run dev -- --host 127.0.0.1
```

## 运行

```sh
cd frontend/e2e
npm run check            # 依次跑 check24、check24-extra、check25
# 或只跑一个：npm run check25
```

页面地址默认 `http://127.0.0.1:5173/`，可用 `BASE_URL` 覆盖。截图写到夹具目录的 `practice*.png`，已加入 `.gitignore`。

## 文件

- `browser.cjs`：启动器；把 HOME/XDG 指向 `runtime/`、TMPDIR 指向短临时目录，保证一次性浏览器配置并避开 Chrome 套接字路径上限。
- `check24.cjs`：答对动线、导航 `aria-current`、手机 Tutor 面板与焦点。
- `check24-extra.cjs`：大字号、矮视口、减少动态效果、沉浸入口。
- `check25.cjs`：答错后 Tutor 引导、切题隔离、流式状态与读屏播报。
- `slow_backend_25.py`：让 Tutor 流式回复变慢的 FastAPI 夹具。
