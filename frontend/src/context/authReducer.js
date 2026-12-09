// ---------------------------------------------------------------------------
// authReducer.js - the auth state machine (15.8 useReducer pattern).
//
// Pure function, no React: (oldState, action) -> newState. Kept in its own
// file so it can be unit tested without rendering anything.
//
//   status: 'checking'  app just loaded, asking the server "who am I"
//           'anonymous' no valid cookie
//           'signedIn'  user is set
// ---------------------------------------------------------------------------
export const initialAuth = { status: 'checking', user: null, error: null }

export function authReducer(state, action) {
  switch (action.type) {
    case 'SIGNED_IN':
      return { status: 'signedIn', user: action.user, error: null }
    case 'SIGNED_OUT':
      return { status: 'anonymous', user: null, error: null }
    case 'FAILED':
      // keep the user anonymous, remember why for the form to show
      return { status: 'anonymous', user: null, error: action.error }
    default:
      return state     // unknown action: return the SAME object, so React skips the re-render
  }
}
