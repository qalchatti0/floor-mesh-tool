// ---------------------------------------------------------------------------
// App.jsx - routes and the page frame.
//
//   /login, /register      AuthPage           public
//   /demo                  DemoPage           public, static fixtures, no backend
//   /                      ProjectsPage       signed in
//   /projects/:projectId   ProjectPage        signed in - floors + upload
//   /floors/:floorId       FloorPage          signed in - mesh, review, export
//
// The URLs mirror the API's resource nesting (Step 3 route map): a floor id
// is globally unique, so a floor page does not need its project in the URL.
// ---------------------------------------------------------------------------
import { BrowserRouter, Routes, Route, Navigate, Link, useLocation } from 'react-router-dom'
import { AuthProvider, useAuth } from './context/AuthContext.jsx'
import AuthPage from './pages/AuthPage.jsx'
import ProjectsPage from './pages/ProjectsPage.jsx'
import ProjectPage from './pages/ProjectPage.jsx'
import FloorPage from './pages/FloorPage.jsx'
import DemoPage from './pages/DemoPage.jsx'

// The route guard on the React side. It is a convenience, not security: the
// API checks the cookie on every request regardless of what this does.
function RequireSignedIn({ children }) {
  const { status } = useAuth()
  const location = useLocation()
  if (status === 'checking') return <div className="loading">Checking your session…</div>
  if (status !== 'signedIn') return <Navigate to="/login" replace state={{ from: location.pathname }} />
  return children
}

function Frame({ children }) {
  const { user, logout } = useAuth()
  return (
    <div className="app">
      <header>
        <h1><Link to="/" className="brand">Floor Mesh Tool</Link></h1>
        <span className="sub">ETABS floor → conforming quad mesh → ETABS / Perform3D</span>
        <nav className="nav">
          <Link to="/demo">Demo</Link>
          {user ? (
            <>
              <Link to="/">Projects</Link>
              <span className="who">{user.email}</span>
              <button className="link" onClick={logout}>Log out</button>
            </>
          ) : (
            <Link to="/login">Log in</Link>
          )}
        </nav>
      </header>
      {children}
    </div>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Frame>
          <Routes>
            <Route path="/login" element={<AuthPage mode="login" />} />
            <Route path="/register" element={<AuthPage mode="register" />} />
            <Route path="/demo" element={<DemoPage />} />
            <Route path="/" element={<RequireSignedIn><ProjectsPage /></RequireSignedIn>} />
            <Route path="/projects/:projectId" element={<RequireSignedIn><ProjectPage /></RequireSignedIn>} />
            <Route path="/floors/:floorId" element={<RequireSignedIn><FloorPage /></RequireSignedIn>} />
            <Route path="*" element={<div className="error">Page not found. <Link to="/">Back to projects</Link></div>} />
          </Routes>
        </Frame>
      </AuthProvider>
    </BrowserRouter>
  )
}
