// Express 4 does not catch a rejected promise from an async route handler -
// the request just hangs. Wrapping every async handler sends the rejection to
// next(), and so to the central error handler.
//
//   router.get('/', asyncHandler(async (req, res) => { ... }))
export default function asyncHandler(fn) {
  return (req, res, next) => Promise.resolve(fn(req, res, next)).catch(next)
}
