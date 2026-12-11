# Frontend

React + Vite + TypeScript. Layout: main window (2/3) with the Workspace ("Espai de Treball") and
Vault ("Dipòsit de Dades") tabs, plus the chat ("Parla amb l'Agent") on the right.

```bash
cp .env.example .env
npm install
npm run dev        # http://localhost:5173, proxies /api to the backend
npm run build      # type-check + production build
```

- `src/api/types.ts` mirrors `src/backend/app/schemas.py`; `src/api/client.ts` has one function per endpoint.
- `src/state/workspace.ts` is the shared store that keeps the chat and the workspace in sync.
- `src/features/{workspace,vault,chat}` hold one folder per area; UI strings live in `src/i18n/ca.ts`.
