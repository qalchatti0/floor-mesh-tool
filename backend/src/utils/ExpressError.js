// An Error that carries an HTTP status. Thrown anywhere, turned into a JSON
// response by the ONE error handler in app.js (19.3 / 19.4 pattern).
export default class ExpressError extends Error {
  constructor(message, status = 500, details = undefined) {
    super(message)
    this.status = status
    this.details = details
  }
}
