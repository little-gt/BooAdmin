# BooAdmin Asset Build

`resources/` is the **only editable source directory** for the theme’s front-end resources; `admin/css/` and `admin/js/` are runtime outputs,
and should not be manually modified except by the build script. The old `config/` directory has been fully migrated here.

## Directory Responsibilities

| Path | Role | Editable |
| ---- | ---- | ------ |
| `css/*.css` | 7 manually maintained CSS files: `normalize`, `grid`, `style`, `light`, `dark`, `neo`, `nprogress` | ✅ |
| `js/*.js` | 11 JS source files: 8 third-party/Typecho core copies + 3 theme-specific scripts (`booadmin`, `neo-theme`, `nprogress`) | ✅ |
| `js/README.md` | Vendor sources, version table, and synchronization conventions with Typecho core scripts | ✅ |
| `v3/` | Tailwind CSS v3 entry point and semantic color palette (**the only authoritative build chain**) | ✅ |
| `build.json` | Build manifest: source files → outputs, task types, tool paths | ✅ |
| `tester.py` | Command-line tool for validation and compilation | ✅ |
| `../package.json` | Project-internal npm projects (tailwindcss 3.4.19 + terser + clean-css-cli) | ✅ |
| `../node_modules/` | Local dependencies, **already ignored in `.gitignore`** | ❌ |
| `../admin/css/`, `../admin/js/` | Artifacts distributed with the theme | ❌ Written only by the build |

Tailwind, terser, and clean-css all run via the **project-internal Node CLI** (`node_modules/.bin/`) and no longer use the standalone `.exe` files in the repository root directory;
the two `.exe` files are retained solely for backward compatibility. In v4, `@theme` cannot distinguish between `bg-white` (which darkens)
and `text-white` (which remains light) in dark mode, so it is not included in the build.

## Environment Requirements

- Python 3 (uses only the standard library; no `pip install` required)
- Node.js 18+ and npm
- Run `npm install` once in the **project root directory**: this will install the local `tailwindcss@3.4.19`,
  `terser`, and `clean-css-cli` based on `package.json`; commit `package-lock.json` to the repository, but do not include `node_modules/`

## Usage

Run in the **project root directory** (both commands are equivalent; the first is simply an npm script wrapper):

```bash
npm run all                          # Check sources → Build → Check output (equivalent to `python resources/tester.py`)
npm run check                        # Check only; do not write files
npm run build                        # Build only
python resources/tester.py build --group js   # Build only JS tasks
python resources/tester.py check --group css  # Check CSS tasks only
```

`--group` can be set to `css`, `js`, `tailwind`, or `all`. An exit code of `0` indicates all tests passed; `1` indicates an error.
`[WARN]` is non-blocking (typically indicating that the output is older than the source; simply run `build` to resolve).

### `check` Validation Criteria

- `build.json` structure, source file existence, output written only to `admin/`, and no conflicts in target paths;
- New, unregistered `.css` or `.js` files in the source directory will trigger an immediate error, preventing modified files from being excluded from the build chain;
- Whether the local npm CLI is ready (prompts `npm install` if missing);
- Curly braces and comments are properly balanced in each CSS file, and each JS file passes `node --check`;
- Tailwind hierarchy: `input-base.css` must only contain `@tailwind base`, while `input.css` must not contain `@tailwind base`;
- Minified JS and CSS files must retain the `/*! ... */` license comments from the source files;
- Tailwind output must not contain `:root` or hard-coded theme colors (Tailwind’s own `--tw-*` and
  `var(--booadmin-*, fallback value)` are valid exceptions).

### `build` task types (see `build.json`)

| kind | Behavior |
| ---- | ---- |
| `minify-css` | Use the local `cleancss` to minify **all 7 manually maintained CSS files** to `admin/css/`, preserving `/*!` comments |
| `minify-js` | Minifies **all 11 JS files** (vendor + theme-specific) using the local Terser command `-c -m --comments ‘/^!/’`, preserving license blocks |
| `tailwind` | Compile the `v3/` entry point using the local `tailwindcss` Node CLI to generate `tailwind-base.css` and `tailwind.css` |

The `copy` type is still supported by tester, but no tasks in the current manifest use it: all CSS and JS are minified.

> Terser discards `/*!` comments that are not in the file header (e.g., jQuery.ScrollTo in `typecho.js`),
> while Tester automatically restores these blocks to the top of the output to prevent license information from being lost.

## Mandatory Styling Conventions

1. **Both Tailwind outputs must be built, and the loading order is fixed**:
   `normalize.css` → `tailwind-base.css` (preflight) → `grid/style/light/dark.css`
   → `tailwind.css` (components + utilities, last) → `neo.css` / `nprogress.css` (on demand).
   This order is specified in `admin/header.php` and must not be altered.
2. **Do not re-import literal color value patches**. All colors in the palette are mapped to
   `--booadmin-*` semantic variables in `v3/tailwind.config.js`; the **sole source** of these variable values is `css/light.css` and `css/dark.css`;
   Do not add `.bg-xxx { ... !important }` to `dark.css`.
3. **New source files**: Place them in `resources/css/` or `resources/js/`, add tasks to `build.json`,
   run `npm run all`, then update `BOOADMIN_VERSION` in `admin/common.php` to invalidate the `?v=` cache.
4. **After upgrading Typecho**: Copy the uncompressed core file `admin/js/typecho.js` to `resources/js/`,
   compare the differences, and rebuild; do not modify `admin/js/typecho.js` directly. See `js/README.md` for details.