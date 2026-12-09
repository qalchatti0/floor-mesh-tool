// ---------------------------------------------------------------------------
// app.js - BUILDS the Express app; server.js STARTS it.
//
// Kept apart so a test can import the app and send it requests without
// opening a port (19.5 / Implementation Step 8). The database and the mesh
// client are passed IN, so a test can hand it a test database and a fake
// mesh service.
//
// Middleware order (19.4 §9) - each line needs the ones above it:
//   cors -> json body -> cookies -> /api routes -> static React build -> 404 -> error handler
// ---------------------------------------------------------------------------
import path from 'node:path'
import fs from 'node:fs'
import express from 'express'
import cors from 'cors'
import cookieParser from 'cookie-parser'
import { buildRouter } from './routes/index.js'
import { notFound, errorHandler } from './middleware/errors.js'

export function buildApp({ db, meshClient, staticDir = null }) {
  const app = express()

  // In development React runs on Vite's port (5173) and calls this API on 3001.
  // credentials: true lets the browser send the jwt cookie cross-port.
  // In production the API serves the React build itself (same origin), so CORS
  // is not involved at all.
  app.use(cors({ origin: (process.env.CORS_ORIGIN || 'http://localhost:5173').split(','), credentials: true }))
  app.use(express.json({ limit: '5mb' }))
  app.use(cookieParser())

  app.use('/api', buildRouter({ db, meshClient }))
  app.use('/api', notFound)

  // Serve the built React app, and send every non-API path to index.html so
  // a browser refresh on /floors/12 still loads the app (client-side routing).
  if (staticDir && fs.existsSync(path.join(staticDir, 'index.html'))) {
    app.use(express.static(staticDir))
    // A regular expression rather than '*': Express 5 no longer accepts a bare '*' path.
    app.get(/^\/(?!api\/).*/, (req, res) => res.sendFile(path.join(staticDir, 'index.html')))
  }

  app.use(errorHandler)
  return app
}
