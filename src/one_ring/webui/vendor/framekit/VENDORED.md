# Vendored: framekit (frontend build kit)

- Source: framekit, commit fe31d117f6a9f32db70f78eaf2416880ffe54fe4
- Licence: MIT, see `LICENSE` in this directory
- Files: the built `dist/index.js` (framework-agnostic core; the source map comment
  removed) and `dist/styles.css`. Nothing else is modified.
- One Ring uses `createTone`, `frameStyles`, `themeCssVars`, `toCssText`, `toUnitStyle`
  and `mixHex`. The React adapters are not used.

To update: build the kit (`npm run build` in a copy of it) and copy the same two files.
