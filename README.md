# Daily arXiv Audio Radar

一个可部署到 GitHub Pages 的静态网页项目，用来查看 arXiv `cs.SD`（Sound）和 `eess.AS`（Audio and Speech Processing）最近更新的论文。

默认能力：

- 进入页面时自动加载最近 5 个有更新的日期
- 支持切换到某一天查看
- 展示标题、作者、类别、abstract
- 合并两个分类并自动去重
- 可部署到 GitHub Pages，打开网页即看

限制：

- 静态站点默认不提供在线中文翻译
- 按天数据默认生成最近 14 天

## 本地生成数据

项目没有第三方依赖，直接用 Python 3.11+ 即可：

```bash
python3 scripts/generate_static_data.py
```

生成后如果想本地预览，可以继续运行：

```bash
python3 app.py
```

然后打开：

```text
http://127.0.0.1:8000
```

## GitHub Pages 部署

仓库里已经带了 [deploy-pages.yml](/Users/bytedance/Documents/codex_home/.github/workflows/deploy-pages.yml)。

你只需要：

1. 把仓库推到 GitHub。
2. 确保默认分支是 `main`。
3. 在 GitHub 仓库设置里把 Pages Source 设成 `GitHub Actions`。
4. 等待 Actions 首次跑完。

工作流会：

- 每次 push 到 `main` 时重新生成数据并部署
- 支持手动触发
- 每天定时更新两次

## 环境变量

```bash
export APP_TIMEZONE=Asia/Shanghai
export PORT=8000
```

说明：

- `APP_TIMEZONE` 控制“今天”的定义，默认是 `Asia/Shanghai`
- GitHub Pages 部署不需要额外密钥

## 使用方式

1. 打开 GitHub Pages 页面。
2. 默认会加载最近 5 个有更新的日期，并按日期分组展示。
3. 也可以切换日期，只看某一天。
4. 如果某一天没有数据，通常是该日期没有新发布，或超出了最近 14 天静态范围。

## 目录结构

```text
.
├── .github/workflows/deploy-pages.yml
├── app.py
├── README.md
├── scripts/generate_static_data.py
└── static
    ├── app.js
    ├── data
    ├── index.html
    └── styles.css
```
