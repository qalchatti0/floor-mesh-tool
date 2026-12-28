import ExpressError from '../utils/ExpressError.js'

// 404 for any /api route nothing else matched.
export function notFound(req, res, next) {
  next(new ExpressError(`no route for ${req.method} ${req.originalUrl}`, 404))
}

// The ONE error handler. Four arguments, or Express treats it as ordinary
// middleware and never calls it with an error (19.3 §6).
// eslint-disable-next-line no-unused-vars
export function errorHandler(err, req, res, next) {
  // Postgres error codes -> HTTP. 23505 is the Postgres twin of Mongo's 11000.
  if (err.code === '23505') {
    err = new ExpressError('that already exists', 409, err.detail)
  } else if (err.code === '23503' || err.code === '23514') {
    err = new ExpressError('the database refused that change', 400, err.detail)
  } else if (err.code === 'LIMIT_FILE_SIZE') {
    err = new ExpressError('file too large', 413)
  }
  const status = err.status || 500
  if (status >= 500 && process.env.NODE_ENV !== 'test') console.error(err)
  res.status(status).json({
    error: status >= 500 ? 'internal error' : err.message,
    ...(err.details && status < 500 ? { details: err.details } : {}),
  })
}
