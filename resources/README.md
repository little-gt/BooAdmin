# BooAdmin 资源构建 / Assets Build

`resources/` 是主题前端资源的**唯一可编辑源目录**；`admin/css/`、`admin/js/` 是运行时产物，
除构建脚本外不要手工修改。旧目录 `config/` 已整体迁移到这里。

## 目录职责

| 路径 | 角色 | 可编辑 |
| ---- | ---- | ------ |
| `css/*.css` | 手工维护的 7 个 CSS：`normalize`、`grid`、`style`、`light`、`dark`、`neo`、`nprogress` | ✅ |
| `js/*.js` | 11 个 JS 源：8 个第三方/Typecho 核心副本 + 3 个主题自有脚本（`booadmin`、`neo-theme`、`nprogress`） | ✅ |
| `js/README.md` | vendor 来源、版本表与 Typecho 核心脚本同步约定 | ✅ |
| `v3/` | Tailwind CSS v3 入口与语义调色板（**唯一权威构建链**） | ✅ |
| `build.json` | 构建清单：源文件 → 产物、任务类型、工具路径 | ✅ |
| `tester.py` | 检查 / 编译命令行工具 | ✅ |
| `../package.json` | 项目内 npm 工程（tailwindcss 3.4.19 + terser + clean-css-cli） | ✅ |
| `../node_modules/` | 本地依赖，**已在 `.gitignore` 中忽略** | ❌ |
| `../admin/css/`、`../admin/js/` | 随主题分发的产物 | ❌ 只由构建写入 |

Tailwind、terser 与 clean-css 都走**项目内 Node CLI**（`node_modules/.bin/`），不再使用仓库根目录的
独立 `.exe`；两个 exe 仅作历史兼容保留，v4 的 `@theme` 无法区分暗色下 `bg-white`（变深）
与 `text-white`（保持浅色），不参与构建。

## 环境要求

- Python 3（只用标准库，无需 `pip install`）
- Node.js 18+ 与 npm
- 在**项目根目录**执行一次 `npm install`：按 `package.json` 安装本地 `tailwindcss@3.4.19`、
  `terser` 与 `clean-css-cli`，`package-lock.json` 随仓库提交，`node_modules/` 不入库

## 用法

在**项目根目录**运行（两条命令等价，前者只是 npm script 包装）：

```bash
npm run all                          # 检查源 → 构建 → 检查产物（等价 python resources/tester.py）
npm run check                        # 只检查，不写文件
npm run build                        # 只构建
python resources/tester.py build --group js   # 只构建 JS 任务
python resources/tester.py check --group css  # 只检查 CSS 任务
```

`--group` 可选 `css` / `js` / `tailwind` / `all`。退出码 `0` 表示全部通过，`1` 表示有错误；
`[WARN]` 不阻塞（常见是产物比源旧，执行 `build` 即可）。

### `check` 检查项

- `build.json` 结构、源文件存在性、产物只写入 `admin/`、目标路径无冲突；
- 源目录下出现未登记的新 `.css` / `.js` 会直接报错，避免改了文件却没进构建链；
- 本地 npm CLI 是否就绪（缺失时提示 `npm install`）；
- 每个 CSS 的花括号 / 注释配平，每个 JS 通过 `node --check`；
- Tailwind 分层：`input-base.css` 只能有 `@tailwind base`，`input.css` 不能有 `@tailwind base`；
- 产物不保留任何注释（`/*! ... */` 等只在 `resources/` 源文件中维护）；
- Tailwind 产物不含 `:root`，也不出现硬编码主题色（Tailwind 自身的 `--tw-*` 与
  `var(--booadmin-*, 回退值)` 属于合法例外）。

### `build` 任务类型（见 `build.json`）

| kind | 行为 |
| ---- | ---- |
| `minify-css` | 用本地 `cleancss -O1 specialComments:0` 压缩**全部 7 个手工维护 CSS** 到 `admin/css/` |
| `minify-js` | 用本地 terser `-c -m --comments false` 压缩**全部 11 个 JS**（vendor + 主题自有） |
| `tailwind` | 用本地 `tailwindcss` Node CLI 编译 `v3/` 入口，生成 `tailwind-base.css` 与 `tailwind.css`，随后移除其中的注释 |

`copy` 类型仍被 tester 支持，但当前清单里没有任务使用：CSS 与 JS 全部压缩。

> terser 默认会保留 `/*!` / `@license` 注释，必须显式 `--comments false`；clean-css 默认保留
> 特殊注释，必须 `specialComments:0`；Tailwind 的 `/*! tailwindcss ... */` 由 tester 后处理去掉。

## 必须遵守的样式约定

1. **两个 Tailwind 产物都要构建、且加载顺序固定**：
   `normalize.css` → `tailwind-base.css`（preflight）→ `grid/style/light/dark.css`
   → `tailwind.css`（components + utilities，最后）→ `neo.css` / `nprogress.css`（按需）。
   顺序写在 `admin/header.php`，不要调整。
2. **不要重新引入字面色值补丁**。调色板在 `v3/tailwind.config.js` 中全部映射到
   `--booadmin-*` 语义变量，变量的**唯一取值来源**是 `css/light.css` 与 `css/dark.css`；
   不要在 `dark.css` 里追加 `.bg-xxx { ... !important }`。
3. **新增源文件**：放进 `resources/css/` 或 `resources/js/`，在 `build.json` 中添加任务，
   运行 `npm run all`，再更新 `admin/common.php` 的 `BOOADMIN_VERSION` 让 `?v=` 缓存失效。
4. **升级 Typecho 后**：把核心的未压缩 `admin/js/typecho.js` 复制到 `resources/js/`
   比对差异，重新构建；不要直接改 `admin/js/typecho.js`。细节见 `js/README.md`。
