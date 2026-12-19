# dgbit-ui

The Vue 3 dashboard starts in `src/main.js`. The router in `src/router/index.js`
loads the screens from `src/views/`.

## Quickstart

From the repository root, run

```bash
cd dgbit-ui
npm ci
npm run dev
```

Vite serves the dashboard at `http://localhost:3000` and proxies `/api` to
`http://localhost:8000`. To change the development proxy, edit `vite.config.js`.

Run `npm run build` in `dgbit-ui` to generate the production files in `dist/`.
